"""Protótipo executável – Sistema de Solicitações de Notas Fiscais.

Casos de uso implementados (Releases 1 e 2 da Matriz GUT):
  UC01 Autenticar-se (EU05)
  UC03 Cadastrar solicitação + UC04 Anexar documentos (EU01)
  UC05 Consultar + UC06 Filtrar + UC07 Ver detalhes e histórico (EU02)
  UC09 Analisar solicitação + UC10 Atualizar status e registrar pendência (EU03)
  UC08 Corrigir solicitação pendente (EU06)

Os dados ficam em um banco SQLite (repositorio.py).

Executar:  streamlit run app.py
"""
import pandas as pd
import streamlit as st

import regras as r
from repositorio import Repositorio

st.set_page_config(page_title="Solicitações de Notas Fiscais", page_icon="🧾", layout="wide")


# ---------------------------------------------------------------------------
# Banco de dados e estado da sessão
# ---------------------------------------------------------------------------
@st.cache_resource
def repositorio() -> Repositorio:
    """Uma única conexão de configuração para todo o app: os dados são compartilhados entre os usuários."""
    return Repositorio()


def iniciar_estado():
    ss = st.session_state
    ss.setdefault("usuario", None)          # e-mail do usuário logado
    ss.setdefault("menu", "Início")
    ss.setdefault("etapa", "form")          # form -> conferencia -> confirmacao
    ss.setdefault("rascunho", {})
    ss.setdefault("rascunho_anexos", [])
    ss.setdefault("erros", {})
    ss.setdefault("ultimo_protocolo", None)
    ss.setdefault("detalhe", None)
    ss.setdefault("aviso", None)


def limpar_rascunho():
    ss = st.session_state
    ss.etapa, ss.rascunho, ss.rascunho_anexos, ss.erros = "form", {}, [], {}


def ir_para(pagina: str, detalhe: str | None = None):
    """Callback de navegação (roda antes de o menu ser desenhado)."""
    st.session_state.menu = pagina
    st.session_state.detalhe = detalhe
    if pagina != "Nova solicitação":
        limpar_rascunho()


def ao_trocar_menu():
    st.session_state.detalhe = None
    limpar_rascunho()


def sair():
    st.session_state.usuario = None
    st.session_state.menu = "Início"
    st.session_state.detalhe = None
    limpar_rascunho()


def brl(v: float) -> str:
    return f"R$ {v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def br(d) -> str:
    if d is None:
        return "—"
    return d.strftime("%d/%m/%Y %H:%M") if hasattr(d, "hour") else d.strftime("%d/%m/%Y")


def opcao_index(opcoes, valor):
    return opcoes.index(valor) if valor in opcoes else None


def situacao_prazo(s: r.Solicitacao, momento) -> str:
    if s.status not in r.STATUS_COM_RESPONSAVEL:
        return "—"
    return "Em atraso" if r.em_atraso(s, momento) else "No prazo"


def mostrar_aviso():
    aviso = st.session_state.aviso
    if aviso:
        st.success(aviso)
        st.session_state.aviso = None


def aplicar(acao, s: r.Solicitacao, repo: Repositorio, mensagem: str):
    """Executa uma ação de negócio, grava no banco e recarrega a tela."""
    try:
        acao()
        repo.salvar_andamento(s)
    except r.RegraViolada as e:
        st.error(str(e))
        return
    st.session_state.aviso = mensagem
    st.session_state.detalhe = s.protocolo
    st.rerun()


# ---------------------------------------------------------------------------
# UC01 – Autenticar-se
# ---------------------------------------------------------------------------
def tela_login(repo: Repositorio):
    _, centro, _ = st.columns([1, 1.3, 1])
    with centro:
        st.markdown("## 🧾 Sistema de Solicitações de Notas Fiscais")
        st.caption("Acesso restrito a colaboradores autorizados.")
        with st.form("login"):
            email = st.text_input("E-mail corporativo", placeholder="nome@empresa.com")
            senha = st.text_input("Senha", type="password")
            entrar = st.form_submit_button("Entrar", type="primary")
        if entrar:
            usuarios = repo.listar_usuarios()
            usuario, msg = r.autenticar(usuarios, email, senha)
            alvo = usuarios.get(r.normalizar_email(email))
            if alvo:
                repo.salvar_usuario(alvo)          # tentativas e bloqueio ficam no banco (RN09)
            if usuario:
                st.session_state.usuario = usuario.email
                st.session_state.menu = "Início"
                st.rerun()
            else:
                st.error(msg)

        with st.expander("Esqueci minha senha"):
            with st.form("redefinir"):
                st.text_input("Informe seu e-mail corporativo", key="email_redefinir")
                if st.form_submit_button("Enviar link de redefinição"):
                    # Mesma mensagem exista ou não o e-mail (segurança)
                    st.info("Se o e-mail estiver cadastrado, você receberá um link para redefinir a senha.")

        with st.expander("Usuários de demonstração"):
            st.table(pd.DataFrame([(p, e, s) for e, _, p, s in r.USUARIOS_DEMO],
                                  columns=["Perfil", "E-mail", "Senha"]))


def barra_lateral(u: r.Usuario):
    with st.sidebar:
        st.markdown(f"**{u.nome}**  \n{u.perfil}")
        st.button("Sair", on_click=sair)
        st.divider()
        st.radio("Menu", r.menu_por_perfil(u.perfil), key="menu", on_change=ao_trocar_menu)
        st.divider()
        st.caption("Protótipo – Engenharia de Software 2026.2  \nDados em banco SQLite")


def tela_inicio(u: r.Usuario, sols: list[r.Solicitacao]):
    st.title(f"Olá, {u.nome.split()[0]}!")
    st.write(f"Você entrou com o perfil **{u.perfil}**. Selecione a ação desejada:")
    opcoes = [o for o in r.menu_por_perfil(u.perfil) if o != "Início"]
    cols = st.columns(len(opcoes))
    for col, op in zip(cols, opcoes):
        col.button(op, on_click=ir_para, args=(op,),
                   type="primary" if op in ("Nova solicitação", "Fila de análise") else "secondary")

    momento = r.agora()
    minhas = r.visiveis(sols, u)
    st.divider()
    c1, c2, c3, c4 = st.columns(4)
    if u.perfil == r.RESPONSAVEL:
        fila = r.fila_de_analise(minhas)
        c1.metric("Na fila de análise", len(fila))
        c2.metric("Aguardando análise", sum(s.status == r.AGUARDANDO for s in fila))
        c3.metric("Em análise", sum(s.status == r.EM_ANALISE for s in fila))
        c4.metric("Em atraso", sum(r.em_atraso(s, momento) for s in fila))
    else:
        c1.metric("Solicitações visíveis", len(minhas))
        c2.metric("Pendentes", sum(s.status == r.PENDENTE for s in minhas))
        c3.metric("Concluídas", sum(s.status == r.CONCLUIDA for s in minhas))
        c4.metric("Em atraso", sum(r.em_atraso(s, momento) for s in minhas))
    if u.perfil == r.SOLICITANTE:
        pend = [s.protocolo for s in minhas if s.status == r.PENDENTE]
        if pend:
            st.warning(f"Você tem {len(pend)} solicitação(ões) com pendência para corrigir: {', '.join(pend)}. "
                       "Abra em “Consultar solicitações”.")


# ---------------------------------------------------------------------------
# UC03 / UC04 – Cadastrar solicitação com anexos
# ---------------------------------------------------------------------------
def erro(campo: str):
    msg = st.session_state.erros.get(campo)
    if msg:
        st.error(msg, icon="⚠️")


def tela_formulario(repo: Repositorio, sols: list[r.Solicitacao]):
    ss = st.session_state
    d = ss.rascunho
    st.title("Nova solicitação")
    st.caption("Preencha os dados da nota e anexe os documentos. Campos com * são obrigatórios (RN01).")
    if ss.erros:
        st.warning(f"Corrija {len(ss.erros)} campo(s) destacado(s) antes de continuar.")

    fornecedores = repo.listar_fornecedores()
    empresas_por_regional = repo.empresas_por_regional()
    c1, c2 = st.columns(2)
    with c1:
        fornecedor = st.selectbox("Fornecedor *", fornecedores, index=opcao_index(fornecedores, d.get("fornecedor")),
                                  placeholder="Nome do fornecedor")
        erro("fornecedor")
        regionais = list(empresas_por_regional)
        regional = st.selectbox("Regional *", regionais, index=opcao_index(regionais, d.get("regional")),
                                placeholder="Selecionar regional")
        erro("regional")
        empresas = empresas_por_regional.get(regional, [])
        empresa = st.selectbox("Empresa / Parque *", empresas, index=opcao_index(empresas, d.get("empresa")),
                               placeholder="Selecione primeiro a regional" if not regional else "Selecionar empresa ou parque",
                               disabled=not regional)
        erro("empresa")
        contrato = st.text_input("Contrato SAP *", value=d.get("contrato", ""), placeholder="Número do contrato")
        erro("contrato")
        escopo = st.text_area("Escopo da contratação *", value=d.get("escopo", ""),
                              placeholder="Descrição do objeto contratado", height=100)
        erro("escopo")
    with c2:
        orcamento = st.radio("Orçamento *", ["OPEX", "CAPEX"], index=opcao_index(["OPEX", "CAPEX"], d.get("orcamento")),
                             horizontal=True)
        erro("orcamento")
        numero_nota = st.text_input("Número da nota *", value=d.get("numero_nota", ""), placeholder="Ex.: NF-000123")
        erro("numero_nota")
        valor = st.number_input("Valor total (R$) *", min_value=0.0, step=100.0, format="%.2f",
                                value=d.get("valor"), placeholder="0,00")
        erro("valor")
        data_receb = st.date_input("Data de recebimento *", value=d.get("data_recebimento"), format="DD/MM/YYYY")
        erro("data_recebimento")
        observacoes = st.text_area("Observações", value=d.get("observacoes", ""),
                                   placeholder="Informações complementares", height=100)

    st.subheader("Documentos / anexos *")
    if ss.rascunho_anexos:
        st.write("Já anexados: " + ", ".join(a.nome_arquivo for a in ss.rascunho_anexos))
        if st.button("Remover anexos já adicionados"):
            ss.rascunho_anexos = []
            st.rerun()
    arquivos = st.file_uploader("PDF, XML, JPG ou PNG – até 10 MB por arquivo (RN02)",
                                accept_multiple_files=True, type=sorted(r.FORMATOS_ANEXO))
    erro("anexos")

    b1, b2, _ = st.columns([1, 1, 3])
    b1.button("Cancelar", on_click=ir_para, args=("Início",))
    if b2.button("Continuar", type="primary"):
        dados = dict(fornecedor=fornecedor, regional=regional, empresa=empresa, contrato=contrato, escopo=escopo,
                     orcamento=orcamento, numero_nota=numero_nota, valor=valor, data_recebimento=data_receb,
                     observacoes=observacoes)
        novos = [r.Anexo(f.name, f.size, f.getvalue()) for f in (arquivos or [])]
        ja = {x.nome_arquivo for x in ss.rascunho_anexos}
        anexos = ss.rascunho_anexos + [a for a in novos if a.nome_arquivo not in ja]
        ss.rascunho, ss.rascunho_anexos = dados, anexos
        ss.erros = r.validar_solicitacao(dados, anexos, sols)
        if not ss.erros:
            ss.etapa = "conferencia"
        st.rerun()


def tela_conferencia(u: r.Usuario, repo: Repositorio, sols: list[r.Solicitacao]):
    ss = st.session_state
    d = ss.rascunho
    st.title("Conferência da solicitação")
    st.caption("Confira as informações antes de enviar.")
    linhas = [
        ("Fornecedor", d["fornecedor"]),
        ("Regional / Empresa", f'{d["regional"]} / {d["empresa"]}'),
        ("Contrato SAP", d["contrato"]),
        ("Escopo", d["escopo"]),
        ("Orçamento", d["orcamento"]),
        ("Número da nota", d["numero_nota"]),
        ("Valor total", brl(d["valor"])),
        ("Data de recebimento", br(d["data_recebimento"])),
        ("Observações", d.get("observacoes") or "—"),
        ("Documentos anexados", ", ".join(a.nome_arquivo for a in ss.rascunho_anexos)),
    ]
    st.table(pd.DataFrame(linhas, columns=["Campo", "Valor"]).set_index("Campo"))

    b1, b2, _ = st.columns([1, 1, 3])
    if b1.button("Voltar e editar"):
        ss.etapa = "form"
        st.rerun()
    if b2.button("Confirmar envio", type="primary"):
        # Revalida: outra pessoa pode ter cadastrado a mesma nota nesse meio tempo
        ss.erros = r.validar_solicitacao(d, ss.rascunho_anexos, sols)
        if ss.erros:
            ss.etapa = "form"
        else:
            s = r.montar_solicitacao(d, ss.rascunho_anexos, u)
            try:
                repo.inserir_solicitacao(s)          # gera o protocolo (RN05)
                ss.ultimo_protocolo = s.protocolo
                ss.etapa = "confirmacao"
            except r.RegraViolada as e:              # RN03 garantida pelo banco
                ss.erros = {"numero_nota": str(e)}
                ss.etapa = "form"
        st.rerun()


def tela_confirmacao(sols: list[r.Solicitacao]):
    ss = st.session_state
    s = next((x for x in sols if x.protocolo == ss.ultimo_protocolo), None)
    st.title("Solicitação registrada")
    if s is None:
        st.info("Solicitação registrada.")
        return
    st.success(f"Cadastro realizado com sucesso. Identificador: **{s.protocolo}**")
    st.write(f"Status inicial: **{s.status}**  \n"
             f"Prazo de análise: **{br(r.prazo_analise(s))}** ({r.PRAZO_ANALISE_DIAS_UTEIS} dias úteis – RN10)")
    b1, b2, b3, _ = st.columns([1.2, 1.2, 1, 2])
    b1.button("Consultar solicitação", type="primary", on_click=ir_para,
              args=("Consultar solicitações", s.protocolo))
    if b2.button("Nova solicitação"):
        limpar_rascunho()
        st.rerun()
    b3.button("Voltar ao início", on_click=ir_para, args=("Início",))


def tela_nova_solicitacao(u: r.Usuario, repo: Repositorio, sols: list[r.Solicitacao]):
    etapa = st.session_state.etapa
    if etapa == "conferencia":
        tela_conferencia(u, repo, sols)
    elif etapa == "confirmacao":
        tela_confirmacao(sols)
    else:
        tela_formulario(repo, sols)


# ---------------------------------------------------------------------------
# UC05 / UC06 / UC07 – Consultar, filtrar e ver detalhes (+ UC08 para o Solicitante)
# ---------------------------------------------------------------------------
def tabela_solicitacoes(lista: list[r.Solicitacao], momento) -> pd.DataFrame:
    return pd.DataFrame([{
        "Protocolo": s.protocolo,
        "Fornecedor": s.fornecedor,
        "Nota fiscal": s.numero_nota,
        "Valor": brl(s.valor),
        "Status": s.status,
        "Pendência": s.pendencia or "—",
        "Prazo de análise": br(r.prazo_analise(s)),
        "Situação": situacao_prazo(s, momento),
    } for s in lista])


def tela_consulta(u: r.Usuario, repo: Repositorio, sols: list[r.Solicitacao]):
    ss = st.session_state
    st.title("Consultar solicitações")
    base = r.visiveis(sols, u)
    if u.perfil == r.SOLICITANTE:
        st.caption("Você vê as solicitações que cadastrou (RN06).")
    else:
        st.caption("Seu perfil permite ver as solicitações de todos os solicitantes (RN06).")

    c1, c2, c3 = st.columns([1.2, 1, 1.2])
    fornecedor = c1.selectbox("Fornecedor", ["Todos"] + repo.listar_fornecedores())
    status = c2.selectbox("Status", ["Todos"] + r.STATUS)
    busca = c3.text_input("Buscar nota / protocolo", placeholder="Ex.: SOL-0001 ou NF-1024")
    lista = r.filtrar(base, fornecedor, status, busca)
    momento = r.agora()

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Encontradas", len(lista))
    m2.metric("Pendentes", sum(s.status == r.PENDENTE for s in lista))
    m3.metric("Concluídas", sum(s.status == r.CONCLUIDA for s in lista))
    m4.metric("Em atraso (RN10)", sum(r.em_atraso(s, momento) for s in lista))

    if not lista:
        st.info("Nenhuma solicitação encontrada com esses filtros.")
        return
    st.dataframe(tabela_solicitacoes(lista, momento), hide_index=True)

    protocolos = [s.protocolo for s in lista]
    escolhido = st.selectbox("Abrir detalhes da solicitação", protocolos,
                             index=opcao_index(protocolos, ss.detalhe), placeholder="Selecione um protocolo")
    if escolhido:
        s = next(x for x in lista if x.protocolo == escolhido)
        detalhes(s, repo)
        if u.perfil == r.SOLICITANTE and s.status == r.PENDENTE and s.solicitante == u.email:
            painel_correcao(s, u, repo)


def detalhes(s: r.Solicitacao, repo: Repositorio):
    momento = r.agora()
    st.divider()
    st.subheader(f"Detalhes da solicitação • {s.protocolo}")
    c1, c2 = st.columns(2)
    with c1:
        st.markdown(
            f"**Fornecedor:** {s.fornecedor}  \n"
            f"**Nota fiscal:** {s.numero_nota}  \n"
            f"**Contrato SAP:** {s.contrato}  \n"
            f"**Escopo:** {s.escopo}  \n"
            f"**Regional / Empresa:** {s.regional} / {s.empresa}  \n"
            f"**Orçamento:** {s.orcamento}  \n"
            f"**Valor total:** {brl(s.valor)}  \n"
            f"**Data de recebimento:** {br(s.data_recebimento)}  \n"
            f"**Aberta em:** {br(s.data_abertura)}"
        )
    with c2:
        st.markdown(f"**Status atual:** {s.status}")
        prazo = r.prazo_analise(s)
        if prazo:
            texto = "⏰ **em atraso**" if r.em_atraso(s, momento) else "no prazo"
            st.markdown(f"**Prazo de análise:** {br(prazo)} – {texto}")
        st.markdown(f"**Pendência atual:** {s.pendencia or '—'}")
        ult = s.historico[-1] if s.historico else None
        if ult:
            st.markdown(f"**Última atualização:** {br(ult.data_hora)} – {ult.autor}")
        st.markdown("**Documentos:**")
        for a in s.anexos:
            conteudo = repo.conteudo_anexo(a.id) if a.id else a.conteudo
            if conteudo:
                st.download_button(f"📎 {a.nome_arquivo}", conteudo, file_name=a.nome_arquivo,
                                   key=f"dl_{s.protocolo}_{a.id}")
            else:
                st.write(f"📎 {a.nome_arquivo} (arquivo de demonstração)")

    st.markdown("**Histórico de andamento (RN07)**")
    st.dataframe(pd.DataFrame([{
        "Data/hora": br(h.data_hora), "Autor": h.autor,
        "De": h.status_anterior or "—", "Para": h.status_novo, "Comentário": h.comentario,
    } for h in reversed(s.historico)]), hide_index=True)


def painel_correcao(s: r.Solicitacao, u: r.Usuario, repo: Repositorio):
    """UC08 – Corrigir solicitação pendente (EU06)."""
    st.markdown("#### Corrigir pendência")
    st.warning(f"Pendência registrada pelo Responsável: {s.pendencia}")
    with st.form(f"correcao_{s.protocolo}", clear_on_submit=True):
        comentario = st.text_area("O que foi corrigido? *", placeholder="Ex.: XML da nota anexado.")
        arquivos = st.file_uploader("Novos documentos (opcional)", accept_multiple_files=True,
                                    type=sorted(r.FORMATOS_ANEXO), key=f"up_{s.protocolo}")
        enviar = st.form_submit_button("Reenviar para análise", type="primary")
    if enviar:
        novos = [r.Anexo(f.name, f.size, f.getvalue()) for f in (arquivos or [])]
        aplicar(lambda: r.reenviar_correcao(s, u, comentario, novos), s, repo,
                f"{s.protocolo} reenviada para análise. O prazo do Responsável recomeça agora.")


# ---------------------------------------------------------------------------
# UC09 / UC10 – Fila de análise do Responsável pelo lançamento (EU03)
# ---------------------------------------------------------------------------
def tela_fila(u: r.Usuario, repo: Repositorio, sols: list[r.Solicitacao]):
    ss = st.session_state
    st.title("Fila de análise")
    st.caption(f"Solicitações aguardando o Responsável pelo lançamento, das mais urgentes para as menos urgentes. "
               f"Prazo: {r.PRAZO_ANALISE_DIAS_UTEIS} dias úteis a partir da entrada na fila (RN10).")
    momento = r.agora()
    fila = r.fila_de_analise(sols)

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Na fila", len(fila))
    m2.metric("Aguardando análise", sum(s.status == r.AGUARDANDO for s in fila))
    m3.metric("Em análise", sum(s.status == r.EM_ANALISE for s in fila))
    m4.metric("Em atraso", sum(r.em_atraso(s, momento) for s in fila))

    if not fila:
        st.success("Nenhuma solicitação na fila.")
    else:
        st.dataframe(pd.DataFrame([{
            "Protocolo": s.protocolo,
            "Fornecedor": s.fornecedor,
            "Nota fiscal": s.numero_nota,
            "Valor": brl(s.valor),
            "Status": s.status,
            "Entrou na fila": br(s.entrada_fila),
            "Prazo de análise": br(r.prazo_analise(s)),
            "Situação": situacao_prazo(s, momento),
        } for s in fila]), hide_index=True)

        protocolos = [s.protocolo for s in fila]
        escolhido = st.selectbox("Abrir solicitação para análise", protocolos,
                                 index=opcao_index(protocolos, ss.detalhe), placeholder="Selecione um protocolo")
        if escolhido:
            s = next(x for x in fila if x.protocolo == escolhido)
            detalhes(s, repo)
            painel_analise(s, u, repo)

    pendentes = [s for s in sols if s.status == r.PENDENTE]
    with st.expander(f"Aguardando correção do solicitante ({len(pendentes)})"):
        if pendentes:
            st.dataframe(pd.DataFrame([{
                "Protocolo": s.protocolo, "Fornecedor": s.fornecedor, "Nota fiscal": s.numero_nota,
                "Pendência": s.pendencia,
            } for s in pendentes]), hide_index=True)
        else:
            st.write("Nenhuma.")


def painel_analise(s: r.Solicitacao, u: r.Usuario, repo: Repositorio):
    st.markdown("#### Registrar andamento")
    if s.status == r.AGUARDANDO:
        st.write("Inicie a análise para registrar uma pendência ou concluir o lançamento.")
        if st.button("Iniciar análise", type="primary", key=f"iniciar_{s.protocolo}"):
            aplicar(lambda: r.atualizar_status(s, r.EM_ANALISE, u), s, repo,
                    f"Análise de {s.protocolo} iniciada.")
    elif s.status == r.EM_ANALISE:
        with st.form(f"analise_{s.protocolo}", clear_on_submit=True):
            decisao = st.radio("Resultado da análise", ["Registrar pendência", "Concluir lançamento"],
                               horizontal=True)
            comentario = st.text_area("Descrição da pendência / observação",
                                      placeholder="Obrigatória para pendência (RN11). Ex.: anexar o XML da nota.")
            salvar = st.form_submit_button("Salvar atualização", type="primary")
        if salvar:
            novo = r.PENDENTE if decisao == "Registrar pendência" else r.CONCLUIDA
            msg = (f"Pendência registrada em {s.protocolo}. O solicitante verá o pedido de correção."
                   if novo == r.PENDENTE else f"{s.protocolo} concluída.")
            aplicar(lambda: r.atualizar_status(s, novo, u, comentario), s, repo, msg)


# ---------------------------------------------------------------------------
# Funções previstas para a próxima release (fora do protótipo)
# ---------------------------------------------------------------------------
def tela_futura(nome: str, release: str, estoria: str):
    st.title(nome)
    st.info(f"Funcionalidade prevista para a {release} ({estoria}), conforme a Matriz GUT. "
            "Fora do escopo deste protótipo.")


# ---------------------------------------------------------------------------
# Roteamento
# ---------------------------------------------------------------------------
def main():
    iniciar_estado()
    repo = repositorio()
    u = repo.obter_usuario(st.session_state.usuario) if st.session_state.usuario else None
    if u is None:
        tela_login(repo)
        return
    if st.session_state.menu not in r.menu_por_perfil(u.perfil):   # RN06
        st.session_state.menu = "Início"
    barra_lateral(u)
    mostrar_aviso()
    sols = repo.listar_solicitacoes()
    pagina = st.session_state.menu
    if pagina == "Nova solicitação":
        tela_nova_solicitacao(u, repo, sols)
    elif pagina == "Consultar solicitações":
        tela_consulta(u, repo, sols)
    elif pagina == "Fila de análise":
        tela_fila(u, repo, sols)
    elif pagina == "Painel gerencial":
        tela_futura("Painel gerencial", "Release 3", "EU04")
    else:
        tela_inicio(u, sols)


main()
