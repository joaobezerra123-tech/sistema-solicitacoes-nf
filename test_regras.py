"""Testes das regras de negócio e do banco (roteiro de validação CT01–CT14 do documento).

Executar:  python -m pytest -q   (ou: python test_regras.py)
"""
import os
import sys
import tempfile
from datetime import date, datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import regras as r  # noqa: E402
from repositorio import Repositorio  # noqa: E402

AGORA = datetime(2026, 11, 27, 10, 0)   # sexta-feira, 10h
HOJE = AGORA.date()


def base():
    us = r.usuarios_iniciais()
    return us, r.solicitacoes_iniciais(us, AGORA)


def dados_validos(**extra):
    d = dict(fornecedor="Delta Ferragens", regional="Nordeste", empresa="Parque Solar Sertão",
             contrato="4600099999", escopo="Ferragens diversas", orcamento="OPEX",
             numero_nota="NF-7777", valor=1500.0, data_recebimento=HOJE, observacoes="")
    d.update(extra)
    return d


PDF = [r.Anexo("nota.pdf", 50_000)]


def nova(us, momento=AGORA):
    return r.montar_solicitacao(dados_validos(), PDF, us["solicitante@empresa.com"], momento)


# --- UC01 / RN09 -----------------------------------------------------------
def test_ct01_senha_errada_mensagem_generica():
    us, _ = base()
    u, msg = r.autenticar(us, "solicitante@empresa.com", "errada")
    assert u is None and msg == r.MSG_INVALIDO
    u, msg = r.autenticar(us, "naoexiste@empresa.com", "x")
    assert u is None and msg == r.MSG_INVALIDO


def test_ct02_bloqueio_apos_5_tentativas():
    us, _ = base()
    for _ in range(4):
        r.autenticar(us, "gestor@empresa.com", "x", AGORA)
    u, msg = r.autenticar(us, "gestor@empresa.com", "x", AGORA)
    assert u is None and "bloqueado" in msg
    u, msg = r.autenticar(us, "gestor@empresa.com", "Gest@2026", AGORA + timedelta(minutes=5))
    assert u is None and "bloqueado" in msg
    u, msg = r.autenticar(us, "gestor@empresa.com", "Gest@2026", AGORA + timedelta(minutes=16))
    assert u is not None and msg == ""


def test_ct03_menu_por_perfil():
    us, _ = base()
    u, _ = r.autenticar(us, "Solicitante@Empresa.com ", "Solic@2026")
    assert u.perfil == r.SOLICITANTE
    assert "Nova solicitação" in r.menu_por_perfil(r.SOLICITANTE)
    assert "Nova solicitação" not in r.menu_por_perfil(r.GESTOR)
    assert "Fila de análise" in r.menu_por_perfil(r.RESPONSAVEL)
    assert "Fila de análise" not in r.menu_por_perfil(r.SOLICITANTE)


# --- UC03 / RN01–RN05 ------------------------------------------------------
def test_ct04_campo_obrigatorio():
    _, sols = base()
    assert "numero_nota" in r.validar_solicitacao(dados_validos(numero_nota=""), PDF, sols, HOJE)
    erros = r.validar_solicitacao(dados_validos(fornecedor=None, orcamento=None), PDF, sols, HOJE)
    assert {"fornecedor", "orcamento"} <= set(erros)


def test_ct05_anexo_obrigatorio_e_formato():
    _, sols = base()
    assert "anexos" in r.validar_solicitacao(dados_validos(), [], sols, HOJE)
    assert "anexos" in r.validar_solicitacao(dados_validos(), [r.Anexo("planilha.xlsx", 10)], sols, HOJE)
    assert "anexos" in r.validar_solicitacao(dados_validos(), [r.Anexo("g.pdf", 11 * 1024 * 1024)], sols, HOJE)


def test_rn04_valor_e_data():
    _, sols = base()
    assert "valor" in r.validar_solicitacao(dados_validos(valor=0), PDF, sols, HOJE)
    futura = HOJE + timedelta(days=1)
    assert "data_recebimento" in r.validar_solicitacao(dados_validos(data_recebimento=futura), PDF, sols, HOJE)


def test_ct06_nota_duplicada():
    _, sols = base()
    erros = r.validar_solicitacao(dados_validos(fornecedor="Alfa Materiais", numero_nota="nf 1024"), PDF, sols, HOJE)
    assert "SOL-0001" in erros["numero_nota"]
    assert r.validar_solicitacao(dados_validos(numero_nota="NF-1024"), PDF, sols, HOJE) == {}


def test_ct07_cadastro_gera_protocolo():
    us, sols = base()
    s = r.criar_solicitacao(dados_validos(), PDF, us["solicitante@empresa.com"], sols, AGORA)
    assert s.protocolo == "SOL-0006"
    assert s.status == r.AGUARDANDO and s.entrada_fila == AGORA
    assert len(s.historico) == 1 and s.historico[0].status_novo == r.AGUARDANDO


# --- UC05 / RN06 -----------------------------------------------------------
def test_ct08_filtro_por_fornecedor():
    us, sols = base()
    lista = r.filtrar(r.visiveis(sols, us["gestor@empresa.com"]), fornecedor="Alfa Materiais")
    assert {s.protocolo for s in lista} == {"SOL-0001", "SOL-0003"}
    assert [s.protocolo for s in r.filtrar(sols, busca="nf-1023")] == ["SOL-0002"]


def test_ct09_visibilidade_por_perfil():
    us, sols = base()
    assert len(r.visiveis(sols, us["solicitante@empresa.com"])) == 3
    assert len(r.visiveis(sols, us["gestor@empresa.com"])) == 5
    assert len(r.visiveis(sols, us["carlos@empresa.com"])) == 2


def test_ct10_historico_com_autor():
    _, sols = base()
    pend = next(s for s in sols if s.protocolo == "SOL-0002")
    assert pend.historico[-1].status_novo == r.PENDENTE and pend.historico[-1].autor == "Bruno Fiscal"
    assert pend.pendencia == "Anexar o XML da nota fiscal."


# --- RN10: prazo de 2 dias úteis a partir da entrada na fila -----------------
def test_ct11_prazo_de_analise():
    us, _ = base()
    s = nova(us, datetime(2026, 11, 23, 10, 0))                     # segunda 10h
    assert r.prazo_analise(s) == datetime(2026, 11, 25, 10, 0)       # quarta 10h
    assert not r.em_atraso(s, datetime(2026, 11, 23, 10, 5))         # recém-criada: no prazo
    assert not r.em_atraso(s, datetime(2026, 11, 25, 9, 59))
    assert r.em_atraso(s, datetime(2026, 11, 25, 10, 1))
    sexta = nova(us, datetime(2026, 11, 27, 16, 0))
    assert r.prazo_analise(sexta) == datetime(2026, 12, 1, 16, 0)    # fim de semana não conta
    # data de recebimento antiga NÃO deixa a solicitação atrasada
    antiga = r.montar_solicitacao(dados_validos(data_recebimento=date(2026, 10, 1)), PDF,
                                  us["solicitante@empresa.com"], AGORA)
    assert not r.em_atraso(antiga, AGORA + timedelta(hours=1))


def test_rn10_pendente_e_concluida_nao_atrasam():
    us, sols = base()
    por = {s.protocolo: s for s in sols}
    depois = AGORA + timedelta(days=30)
    assert not r.em_atraso(por["SOL-0002"], depois)                  # pendente: está com o solicitante
    assert not r.em_atraso(por["SOL-0003"], depois)                  # concluída
    assert r.em_atraso(por["SOL-0004"], AGORA)                       # aguardando há 6 dias
    assert not r.em_atraso(por["SOL-0005"], AGORA)                   # entrou há 3 horas
    assert [s.protocolo for s in r.fila_de_analise(sols)][0] == "SOL-0004"


# --- UC09 / UC10: análise pelo Responsável -----------------------------------
def test_ct12_fluxo_de_analise():
    us, _ = base()
    resp, sol = us["responsavel@empresa.com"], us["solicitante@empresa.com"]
    s = nova(us)
    try:
        r.atualizar_status(s, r.EM_ANALISE, sol)
        assert False, "solicitante não pode alterar status"
    except r.RegraViolada as e:
        assert "RN07" in str(e)
    try:
        r.atualizar_status(s, r.CONCLUIDA, resp)
        assert False, "não pode concluir sem iniciar a análise"
    except r.RegraViolada as e:
        assert "RN08" in str(e)
    r.atualizar_status(s, r.EM_ANALISE, resp, momento=AGORA)
    assert s.status == r.EM_ANALISE and s.responsavel == resp.email
    try:
        r.atualizar_status(s, r.PENDENTE, resp, "  ")
        assert False, "pendência exige descrição"
    except r.RegraViolada as e:
        assert "RN11" in str(e)
    r.atualizar_status(s, r.PENDENTE, resp, "Falta o XML", AGORA)
    assert s.status == r.PENDENTE and s.pendencia == "Falta o XML"
    assert [h.status_novo for h in s.historico] == [r.AGUARDANDO, r.EM_ANALISE, r.PENDENTE]


# --- UC08: correção pelo Solicitante -----------------------------------------
def test_ct13_correcao_de_pendencia():
    us, sols = base()
    s = next(x for x in sols if x.protocolo == "SOL-0002")
    try:
        r.reenviar_correcao(s, us["carlos@empresa.com"], "ok", [])
        assert False, "outro solicitante não pode corrigir"
    except r.RegraViolada:
        pass
    try:
        r.reenviar_correcao(s, us["solicitante@empresa.com"], "ok", [r.Anexo("x.exe", 10)])
        assert False, "formato inválido"
    except r.RegraViolada:
        pass
    momento = AGORA + timedelta(days=3)
    r.reenviar_correcao(s, us["solicitante@empresa.com"], "XML anexado", [r.Anexo("nf.xml", 900)], momento)
    assert s.status == r.EM_ANALISE and s.pendencia == "" and s.entrada_fila == momento
    assert s.anexos[-1].nome_arquivo == "nf.xml"
    assert not r.em_atraso(s, momento + timedelta(hours=1))          # prazo recomeça


# --- Banco de dados ----------------------------------------------------------
def test_ct14_banco_compartilha_e_persiste():
    with tempfile.TemporaryDirectory() as pasta:
        caminho = os.path.join(pasta, "teste.db")
        repo = Repositorio(caminho, AGORA)
        sols = repo.listar_solicitacoes()
        assert [s.protocolo for s in sols] == [f"SOL-000{i}" for i in range(1, 6)]
        assert sols[1].pendencia == "Anexar o XML da nota fiscal."

        us = repo.listar_usuarios()
        s = r.montar_solicitacao(dados_validos(), [r.Anexo("nota.pdf", 3, b"PDF")],
                                 us["solicitante@empresa.com"], AGORA)
        repo.inserir_solicitacao(s)
        assert s.protocolo == "SOL-0006"

        # RN03 garantida pelo banco, mesmo sem a validação da tela
        dup = r.montar_solicitacao(dados_validos(numero_nota="nf 7777"), PDF, us["carlos@empresa.com"], AGORA)
        try:
            repo.inserir_solicitacao(dup)
            assert False, "nota duplicada deveria ser recusada"
        except r.RegraViolada as e:
            assert "RN03" in str(e)

        # Outra "sessão" (nova instância) enxerga o que foi gravado
        outra = Repositorio(caminho)
        s2 = next(x for x in outra.listar_solicitacoes() if x.protocolo == "SOL-0006")
        assert outra.conteudo_anexo(s2.anexos[0].id) == b"PDF"
        r.atualizar_status(s2, r.EM_ANALISE, us["responsavel@empresa.com"], momento=AGORA)
        r.atualizar_status(s2, r.PENDENTE, us["responsavel@empresa.com"], "Falta XML", AGORA)
        outra.salvar_andamento(s2)

        s3 = next(x for x in repo.listar_solicitacoes() if x.protocolo == "SOL-0006")
        assert s3.status == r.PENDENTE and s3.pendencia == "Falta XML"
        assert s3.responsavel == "responsavel@empresa.com" and len(s3.historico) == 3

        r.reenviar_correcao(s3, us["solicitante@empresa.com"], "Enviado", [r.Anexo("n.xml", 3, b"XML")], AGORA)
        repo.salvar_andamento(s3)
        s4 = next(x for x in outra.listar_solicitacoes() if x.protocolo == "SOL-0006")
        assert s4.status == r.EM_ANALISE and s4.pendencia == "" and len(s4.anexos) == 2

        # Bloqueio de login fica no banco (vale para qualquer aba ou navegador)
        u = us["gestor@empresa.com"]
        for _ in range(5):
            r.autenticar({u.email: u}, u.email, "x", AGORA)
        repo.salvar_usuario(u)
        assert outra.obter_usuario("gestor@empresa.com").bloqueado_ate is not None


if __name__ == "__main__":
    fns = [v for k, v in dict(globals()).items() if k.startswith("test_")]
    for f in fns:
        f()
        print("ok  ", f.__name__)
    print(f"{len(fns)} testes passaram.")
