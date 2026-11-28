"""Protótipo executável – Sistema de Solicitações de Notas Fiscais.

Casos de uso implementados:
  UC01 Autenticar-se (EU05)
  UC03 Cadastrar solicitação + UC04 Anexar documentos (EU01)
  UC05 Consultar solicitações + UC06 Filtrar + UC07 Ver detalhes (EU02)

Executar:  streamlit run app.py
"""
from datetime import date

import pandas as pd
import streamlit as st

import regras as r

st.set_page_config(page_title="Solicitações de Notas Fiscais", page_icon="🧾", layout="wide")


# ---------------------------------------------------------------------------
# Estado da sessão (os dados ficam em memória: protótipo)
# ---------------------------------------------------------------------------
def iniciar_estado():
    ss = st.session_state
    if "usuarios" not in ss:
        ss.usuarios = r.usuarios_iniciais()
        ss.solicitacoes = r.solicitacoes_iniciais(ss.usuarios)
    ss.setdefault("usuario", None)          # e-mail do usuário logado
    ss.setdefault("menu", "Início")
    ss.setdefault("etapa", "form")          # form -> conferencia -> confirmacao
    ss.setdefault("rascunho", {})
    ss.setdefault("rascunho_anexos", [])
    ss.setdefault("erros", {})
    ss.setdefault("ultimo_protocolo", None)
    ss.setdefault("detalhe", None)


def usuario_atual() -> r.Usuario | None:
    email = st.session_state.usuario
    return st.session_state.usuarios.get(email) if email else None


def limpar_rascunho():
    ss = st.session_state
    ss.etapa, ss.rascunho, ss.rascunho_anexos, ss.erros = "form", {}, [], {}


def ir_para(pagina: str, detalhe: str | None = None):
    """Callback de navegação (roda antes de o menu ser desenhado)."""
    st.session_state.menu = pagina
    if detalhe:
        st.session_state.detalhe = detalhe
    if pagina != "Nova solicitação":
        limpar_rascunho()


def sair():
    st.session_state.usuario = None
    st.session_state.menu = "Início"
    st.session_state.detalhe = None
    limpar_rascunho()


def brl(v: float) -> str:
    return f"R$ {v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def br(d) -> str:
    return d.strftime("%d/%m/%Y %H:%M") if hasattr(d, "hour") else d.strftime("%d/%m/%Y")


# ---------------------------------------------------------------------------
# UC01 – Autenticar-se
# ---------------------------------------------------------------------------
def tela_login():
    _, centro, _ = st.columns([1, 1.3, 1])
    with centro:
        st.markdown("## 🧾 Sistema de Solicitações de Notas Fiscais")
        st.caption("Acesso restrito a colaboradores autorizados.")
        with st.form("login"):
            email = st.text_input("E-mail corporativo", placeholder="nome@empresa.com")
            senha = st.text_input("Senha", type="password")
            entrar = st.form_submit_button("Entrar", type="primary", use_container_width=True)
        if entrar:
            usuario, msg = r.autenticar(st.session_state.usuarios, email, senha)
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
                    # Mesma mensagem exista ou não o e-mail (RN09 / segurança)
                    st.info("Se o e-mail estiver cadastrado, você receberá um link para redefinir a senha.")

        with st.expander("Usuários de demonstração"):
            st.table(pd.DataFrame([
                ["Solicitante", "solicitante@empresa.com", "Solic@2026"],
                ["Solicitante (outro)", "carlos@empresa.com", "Carlos@2026"],
                ["Responsável pelo lançamento", "responsavel@empresa.com", "Resp@2026"],
                ["Gestor", "gestor@empresa.com", "Gest@2026"],
            ], columns=["Perfil", "E-mail", "Senha"]))


def barra_lateral(u: r.Usuario):
    with st.sidebar:
        st.markdown(f"**{u.nome}**  \n{u.perfil}")
        st.button("Sair", on_click=sair, use_container_width=True)
        st.divider()
        st.radio("Menu", r.menu_por_perfil(u.perfil), key="menu", on_change=limpar_rascunho)
        st.divider()
        st.caption("Protótipo – Engenharia de Software 2026.2")


def tela_inicio(u: r.Usuario):
    st.title(f"Olá, {u.nome.split()[0]}!")
    st.write(f"Você entrou com o perfil **{u.perfil}**. Selecione a ação desejada:")
    opcoes = [o for o in r.menu_por_perfil(u.perfil) if o != "Início"]
    cols = st.columns(len(opcoes))
    for col, op in zip(cols, opcoes):
        col.button(op, on_click=ir_para, args=(op,), use_container_width=True,
                   type="primary" if op == "Nova solicitação" else "secondary")

    minhas = r.visiveis(st.session_state.solicitacoes, u)
    st.divider()
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Solicitações visíveis", len(minhas))
    c2.metric("Pendentes", sum(s.status == r.PENDENTE for s in minhas))
    c3.metric("Concluídas", sum(s.status == r.CONCLUIDA for s in minhas))
    c4.metric("Em atraso", sum(r.em_atraso(s) for s in minhas))


# ---------------------------------------------------------------------------
# UC03 / UC04 – Cadastrar solicitação com anexos
# ---------------------------------------------------------------------------
def erro(campo: str):
    msg = st.session_state.erros.get(campo)
    if msg:
        st.error(msg, icon="⚠️")


def opcao_index(opcoes, valor):
    return opcoes.index(valor) if valor in opcoes else None


def tela_formulario(u: r.Usuario):
    ss = st.session_state
    d = ss.rascunho
    st.title("Nova solicitação")
    st.caption("Preencha os dados da nota e anexe os documentos. Campos com * são obrigatórios (RN01).")
    if ss.erros:
        st.warning(f"Corrija {len(ss.erros)} campo(s) destacado(s) antes de continuar.")

    c1, c2 = st.columns(2)
    with c1:
        fornecedor = st.selectbox("Fornecedor *", r.FORNECEDORES, index=opcao_index(r.FORNECEDORES, d.get("fornecedor")),
                                  placeholder="Nome do fornecedor")
        erro("fornecedor")
        regionais = list(r.EMPRESAS_POR_REGIONAL)
        regional = st.selectbox("Regional *", regionais, index=opcao_index(regionais, d.get("regional")),
                                placeholder="Selecionar regional")
        erro("regional")
        empresas = r.EMPRESAS_POR_REGIONAL.get(regional, [])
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
    b1.button("Cancelar", on_click=ir_para, args=("Início",), use_container_width=True)
    if b2.button("Continuar", type="primary", use_container_width=True):
        dados = dict(fornecedor=fornecedor, regional=regional, empresa=empresa, contrato=contrato, escopo=escopo,
                     orcamento=orcamento, numero_nota=numero_nota, valor=valor, data_recebimento=data_receb,
                     observacoes=observacoes)
        novos = [r.Anexo(f.name, f.size, f.getvalue()) for f in (arquivos or [])]
        anexos = ss.rascunho_anexos + [a for a in novos
                                       if a.nome_arquivo not in {x.nome_arquivo for x in ss.rascunho_anexos}]
        ss.rascunho, ss.rascunho_anexos = dados, anexos
        ss.erros = r.validar_solicitacao(dados, anexos, ss.solicitacoes)
        if not ss.erros:
            ss.etapa = "conferencia"
        st.rerun()


def tela_conferencia(u: r.Usuario):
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
    if b1.button("Voltar e editar", use_container_width=True):
        ss.etapa = "form"
        st.rerun()
    if b2.button("Confirmar envio", type="primary", use_container_width=True):
        # Revalida (outro usuário pode ter cadastrado a mesma nota nesse meio tempo)
        ss.erros = r.validar_solicitacao(d, ss.rascunho_anexos, ss.solicitacoes)
        if ss.erros:
            ss.etapa = "form"
        else:
            s = r.criar_solicitacao(d, ss.rascunho_anexos, u, ss.solicitacoes)
            ss.ultimo_protocolo = s.protocolo
            ss.etapa = "confirmacao"
        st.rerun()


def tela_confirmacao():
    ss = st.session_state
    s = next(x for x in ss.solicitacoes if x.protocolo == ss.ultimo_protocolo)
    st.title("Solicitação registrada")
    st.success(f"Cadastro realizado com sucesso. Identificador: **{s.protocolo}**")
    st.write(f"Status inicial: **{s.status}**")
    b1, b2, b3, _ = st.columns([1.2, 1.2, 1, 2])
    b1.button("Consultar solicitação", type="primary", on_click=ir_para,
              args=("Consultar solicitações", s.protocolo), use_container_width=True)
    if b2.button("Nova solicitação", use_container_width=True):
        limpar_rascunho()
        st.rerun()
    b3.button("Voltar ao início", on_click=ir_para, args=("Início",), use_container_width=True)


def tela_nova_solicitacao(u: r.Usuario):
    etapa = st.session_state.etapa
    if etapa == "conferencia":
        tela_conferencia(u)
    elif etapa == "confirmacao":
        tela_confirmacao()
    else:
        tela_formulario(u)


# ---------------------------------------------------------------------------
# UC05 / UC06 / UC07 – Consultar, filtrar e ver detalhes
# ---------------------------------------------------------------------------
def tela_consulta(u: r.Usuario):
    ss = st.session_state
    st.title("Consultar solicitações")
    base = r.visiveis(ss.solicitacoes, u)
    if u.perfil == r.SOLICITANTE:
        st.caption("Você vê as solicitações que cadastrou (RN06).")
    else:
        st.caption("Seu perfil permite ver as solicitações de todos os solicitantes (RN06).")

    c1, c2, c3 = st.columns([1.2, 1, 1.2])
    fornecedor = c1.selectbox("Fornecedor", ["Todos"] + r.FORNECEDORES)
    status = c2.selectbox("Status", ["Todos"] + r.STATUS)
    busca = c3.text_input("Buscar nota / protocolo", placeholder="Ex.: SOL-0001 ou NF-1024")
    lista = r.filtrar(base, fornecedor, status, busca)

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Encontradas", len(lista))
    m2.metric("Pendentes", sum(s.status == r.PENDENTE for s in lista))
    m3.metric("Concluídas", sum(s.status == r.CONCLUIDA for s in lista))
    m4.metric("Em atraso (RN10)", sum(r.em_atraso(s) for s in lista))

    if not lista:
        st.info("Nenhuma solicitação encontrada com esses filtros.")
        return

    tabela = pd.DataFrame([{
        "Protocolo": s.protocolo,
        "Fornecedor": s.fornecedor,
        "Nota fiscal": s.numero_nota,
        "Valor": brl(s.valor),
        "Recebimento": br(s.data_recebimento),
        "Status": s.status,
        "Pendência": s.pendencia or "—",
        "Atraso": "Sim" if r.em_atraso(s) else "—",
    } for s in lista])
    st.dataframe(tabela, hide_index=True, use_container_width=True)

    protocolos = [s.protocolo for s in lista]
    escolhido = st.selectbox("Abrir detalhes da solicitação", protocolos,
                             index=opcao_index(protocolos, ss.detalhe), placeholder="Selecione um protocolo")
    if escolhido:
        detalhes(next(s for s in lista if s.protocolo == escolhido))


def detalhes(s: r.Solicitacao):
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
            f"**Data de recebimento:** {br(s.data_recebimento)}"
        )
    with c2:
        st.markdown(f"**Status atual:** {s.status}" + ("  ⏰ **em atraso**" if r.em_atraso(s) else ""))
        st.markdown(f"**Pendência atual:** {s.pendencia or '—'}")
        ult = s.historico[-1]
        st.markdown(f"**Última atualização:** {br(ult.data_hora)} – {ult.autor}")
        st.markdown("**Documentos:**")
        for i, a in enumerate(s.anexos):
            if a.conteudo:
                st.download_button(f"📎 {a.nome_arquivo}", a.conteudo, file_name=a.nome_arquivo,
                                   key=f"dl_{s.protocolo}_{i}")
            else:
                st.write(f"📎 {a.nome_arquivo} (arquivo de demonstração)")
    if s.status == r.PENDENTE and usuario_atual().perfil == r.SOLICITANTE:
        st.info("A correção de pendências (EU06 / UC08) está prevista para a Release 2.")

    st.markdown("**Histórico de andamento (RN07)**")
    st.dataframe(pd.DataFrame([{
        "Data/hora": br(h.data_hora), "Autor": h.autor,
        "De": h.status_anterior or "—", "Para": h.status_novo, "Comentário": h.comentario,
    } for h in reversed(s.historico)]), hide_index=True, use_container_width=True)


# ---------------------------------------------------------------------------
# Funções previstas para próximas releases (fora do protótipo)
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
    u = usuario_atual()
    if u is None:
        tela_login()
        return
    if st.session_state.menu not in r.menu_por_perfil(u.perfil):   # RN06
        st.session_state.menu = "Início"
    barra_lateral(u)
    pagina = st.session_state.menu
    if pagina == "Nova solicitação":
        tela_nova_solicitacao(u)
    elif pagina == "Consultar solicitações":
        tela_consulta(u)
    elif pagina == "Fila de análise":
        tela_futura("Fila de análise", "Release 2", "EU03")
    elif pagina == "Painel gerencial":
        tela_futura("Painel gerencial", "Release 3", "EU04")
    else:
        tela_inicio(u)


main()
