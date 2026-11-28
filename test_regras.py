"""Testes das regras de negócio (roteiro de validação CT01–CT10 do documento).

Executar:  python -m pytest -q   (ou: python tests/test_regras.py)
"""
import os
import sys
from datetime import date, datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import regras as r  # noqa: E402

HOJE = date(2026, 11, 27)  # sexta-feira


def base():
    us = r.usuarios_iniciais()
    return us, r.solicitacoes_iniciais(us, HOJE)


def dados_validos(**extra):
    d = dict(fornecedor="Delta Ferragens", regional="Nordeste", empresa="Parque Solar Sertão",
             contrato="4600099999", escopo="Ferragens diversas", orcamento="OPEX",
             numero_nota="NF-7777", valor=1500.0, data_recebimento=HOJE, observacoes="")
    d.update(extra)
    return d


PDF = [r.Anexo("nota.pdf", 50_000)]


def test_ct01_senha_errada_mensagem_generica():
    us, _ = base()
    u, msg = r.autenticar(us, "solicitante@empresa.com", "errada")
    assert u is None and msg == r.MSG_INVALIDO
    u, msg = r.autenticar(us, "naoexiste@empresa.com", "x")
    assert u is None and msg == r.MSG_INVALIDO


def test_ct02_bloqueio_apos_5_tentativas():
    us, _ = base()
    agora = datetime(2026, 11, 27, 10, 0)
    for _ in range(4):
        r.autenticar(us, "gestor@empresa.com", "x", agora)
    u, msg = r.autenticar(us, "gestor@empresa.com", "x", agora)
    assert u is None and "bloqueado" in msg
    u, msg = r.autenticar(us, "gestor@empresa.com", "Gest@2026", agora + timedelta(minutes=5))
    assert u is None and "bloqueado" in msg
    u, msg = r.autenticar(us, "gestor@empresa.com", "Gest@2026", agora + timedelta(minutes=16))
    assert u is not None and msg == ""


def test_ct03_menu_por_perfil():
    us, _ = base()
    u, _ = r.autenticar(us, "Solicitante@Empresa.com ", "Solic@2026")
    assert u.perfil == r.SOLICITANTE
    assert "Nova solicitação" in r.menu_por_perfil(r.SOLICITANTE)
    assert "Nova solicitação" not in r.menu_por_perfil(r.GESTOR)
    assert "Fila de análise" in r.menu_por_perfil(r.RESPONSAVEL)
    assert "Painel gerencial" in r.menu_por_perfil(r.GESTOR)


def test_ct04_campo_obrigatorio():
    _, sols = base()
    erros = r.validar_solicitacao(dados_validos(numero_nota=""), PDF, sols, HOJE)
    assert "numero_nota" in erros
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
    # mesmo número, outro fornecedor: permitido
    assert r.validar_solicitacao(dados_validos(numero_nota="NF-1024"), PDF, sols, HOJE) == {}


def test_ct07_cadastro_gera_protocolo():
    us, sols = base()
    assert r.validar_solicitacao(dados_validos(), PDF, sols, HOJE) == {}
    s = r.criar_solicitacao(dados_validos(), PDF, us["solicitante@empresa.com"], sols)
    assert s.protocolo == "SOL-0005"
    assert s.status == r.AGUARDANDO
    assert len(s.historico) == 1 and s.historico[0].status_novo == r.AGUARDANDO


def test_ct08_filtro_por_fornecedor():
    us, sols = base()
    lista = r.filtrar(r.visiveis(sols, us["gestor@empresa.com"]), fornecedor="Alfa Materiais")
    assert {s.protocolo for s in lista} == {"SOL-0001", "SOL-0003"}
    assert {s.status for s in lista} == {r.EM_ANALISE, r.CONCLUIDA}
    assert [s.protocolo for s in r.filtrar(sols, busca="nf-1023")] == ["SOL-0002"]


def test_ct09_visibilidade_por_perfil():
    us, sols = base()
    assert len(r.visiveis(sols, us["solicitante@empresa.com"])) == 3
    assert len(r.visiveis(sols, us["gestor@empresa.com"])) == 4
    assert len(r.visiveis(sols, us["carlos@empresa.com"])) == 1


def test_ct10_historico_com_autor():
    _, sols = base()
    pend = next(s for s in sols if s.protocolo == "SOL-0002")
    assert pend.historico[-1].status_novo == r.PENDENTE and pend.historico[-1].autor


def test_rn10_atraso():
    _, sols = base()
    atrasadas = {s.protocolo for s in sols if r.em_atraso(s, HOJE)}
    assert "SOL-0004" in atrasadas          # 12 dias, aguardando
    assert "SOL-0003" not in atrasadas      # concluída
    assert "SOL-0001" not in atrasadas      # 2 dias
    assert r.dias_uteis_entre(date(2026, 11, 20), date(2026, 11, 27)) == 5


if __name__ == "__main__":
    fns = [v for k, v in dict(globals()).items() if k.startswith("test_")]
    for f in fns:
        f()
        print("ok  ", f.__name__)
    print(f"{len(fns)} testes passaram.")
