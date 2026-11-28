"""Regras de negócio e modelo de domínio do protótipo.

Este módulo não depende do Streamlit, para que as regras possam ser testadas
isoladamente (ver tests/test_regras.py). Os identificadores RNxx seguem o
Documento de Requisitos.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Optional

# ---------------------------------------------------------------------------
# Constantes de domínio
# ---------------------------------------------------------------------------
SOLICITANTE = "Solicitante"
RESPONSAVEL = "Responsável pelo lançamento"
GESTOR = "Gestor"

AGUARDANDO = "Aguardando análise"
EM_ANALISE = "Em análise"
PENDENTE = "Pendente"
CONCLUIDA = "Concluída"
STATUS = [AGUARDANDO, EM_ANALISE, PENDENTE, CONCLUIDA]

MAX_TENTATIVAS = 5                    # RN09
MINUTOS_BLOQUEIO = 15                 # RN09
FORMATOS_ANEXO = {"pdf", "xml", "jpg", "jpeg", "png"}   # RN02
TAMANHO_MAX_ANEXO = 10 * 1024 * 1024  # RN02 (10 MB)
PRAZO_DIAS_UTEIS = 5                  # RN10

FORNECEDORES = ["Alfa Materiais", "Beta Industrial", "Gama Elétrica", "Delta Ferragens"]
EMPRESAS_POR_REGIONAL = {
    "Nordeste": ["Parque Eólico Serra Azul", "Parque Solar Sertão"],
    "Sudeste": ["Unidade Campinas", "Parque Solar Vale Verde"],
    "Sul": ["Parque Eólico Litoral Sul"],
}

CAMPOS_OBRIGATORIOS = {               # RN01
    "fornecedor": "Fornecedor",
    "regional": "Regional",
    "empresa": "Empresa / Parque",
    "contrato": "Contrato SAP",
    "escopo": "Escopo da contratação",
    "orcamento": "Orçamento (OPEX/CAPEX)",
    "numero_nota": "Número da nota",
    "valor": "Valor total",
    "data_recebimento": "Data de recebimento",
}


# ---------------------------------------------------------------------------
# Classes de domínio (versão simplificada do diagrama de classes)
# ---------------------------------------------------------------------------
@dataclass
class Usuario:
    email: str
    nome: str
    perfil: str
    senha_hash: str
    ativo: bool = True
    tentativas_falhas: int = 0
    bloqueado_ate: Optional[datetime] = None


@dataclass
class Anexo:
    nome_arquivo: str
    tamanho_bytes: int
    conteudo: bytes = b""


@dataclass
class Historico:
    data_hora: datetime
    autor: str
    status_anterior: Optional[str]
    status_novo: str
    comentario: str


@dataclass
class Solicitacao:
    protocolo: str
    solicitante: str                  # e-mail do usuário que abriu
    fornecedor: str
    regional: str
    empresa: str
    contrato: str
    escopo: str
    orcamento: str
    numero_nota: str
    valor: float
    data_recebimento: date
    observacoes: str
    anexos: list[Anexo]
    status: str = AGUARDANDO
    pendencia: str = ""
    data_abertura: datetime = field(default_factory=datetime.now)
    historico: list[Historico] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Autenticação (UC01, RN09)
# ---------------------------------------------------------------------------
_SAL = "eng-soft-2026"


def hash_senha(senha: str) -> str:
    """Guarda só o hash da senha (protótipo: SHA-256 com sal fixo)."""
    return hashlib.sha256((_SAL + senha).encode("utf-8")).hexdigest()


def usuarios_iniciais() -> dict[str, Usuario]:
    dados = [
        ("solicitante@empresa.com", "Ana Souza", SOLICITANTE, "Solic@2026"),
        ("carlos@empresa.com", "Carlos Lima", SOLICITANTE, "Carlos@2026"),
        ("responsavel@empresa.com", "Bruno Fiscal", RESPONSAVEL, "Resp@2026"),
        ("gestor@empresa.com", "Gabriela Gestora", GESTOR, "Gest@2026"),
    ]
    return {e: Usuario(e, n, p, hash_senha(s)) for e, n, p, s in dados}


MSG_INVALIDO = "E-mail ou senha inválidos."


def autenticar(usuarios: dict[str, Usuario], email: str, senha: str,
               agora: Optional[datetime] = None) -> tuple[Optional[Usuario], str]:
    """Retorna (usuario, "") em caso de sucesso ou (None, mensagem)."""
    agora = agora or datetime.now()
    email = (email or "").strip().lower()
    u = usuarios.get(email)
    if u is None:
        return None, MSG_INVALIDO              # mensagem genérica
    if u.bloqueado_ate and agora < u.bloqueado_ate:
        minutos = int((u.bloqueado_ate - agora).total_seconds() // 60) + 1
        return None, f"Acesso bloqueado por excesso de tentativas. Tente novamente em {minutos} min."
    if not u.ativo:
        return None, "Acesso desativado. Procure o administrador do sistema."
    if hash_senha(senha or "") != u.senha_hash:
        u.tentativas_falhas += 1
        if u.tentativas_falhas >= MAX_TENTATIVAS:
            u.bloqueado_ate = agora + timedelta(minutes=MINUTOS_BLOQUEIO)
            u.tentativas_falhas = 0
            return None, f"Acesso bloqueado por {MINUTOS_BLOQUEIO} minutos após {MAX_TENTATIVAS} tentativas inválidas."
        return None, MSG_INVALIDO
    u.tentativas_falhas = 0
    u.bloqueado_ate = None
    return u, ""


def menu_por_perfil(perfil: str) -> list[str]:
    """RN06: opções visíveis para cada perfil."""
    if perfil == SOLICITANTE:
        return ["Início", "Nova solicitação", "Consultar solicitações"]
    if perfil == RESPONSAVEL:
        return ["Início", "Consultar solicitações", "Fila de análise"]
    if perfil == GESTOR:
        return ["Início", "Consultar solicitações", "Painel gerencial"]
    return ["Início"]


# ---------------------------------------------------------------------------
# Cadastro de solicitação (UC03, UC04)
# ---------------------------------------------------------------------------
def extensao(nome: str) -> str:
    return nome.rsplit(".", 1)[-1].lower() if "." in nome else ""


def validar_solicitacao(dados: dict, anexos: list[Anexo], existentes: list[Solicitacao],
                        hoje: Optional[date] = None) -> dict[str, str]:
    """Aplica RN01 a RN04. Retorna {campo: mensagem}; vazio = válido."""
    hoje = hoje or date.today()
    erros: dict[str, str] = {}

    for campo, rotulo in CAMPOS_OBRIGATORIOS.items():         # RN01
        v = dados.get(campo)
        if v is None or (isinstance(v, str) and not v.strip()):
            erros[campo] = f"{rotulo} é obrigatório."

    valor = dados.get("valor")                                # RN04
    if "valor" not in erros and (valor is None or valor <= 0):
        erros["valor"] = "O valor total deve ser maior que zero."
    dr = dados.get("data_recebimento")
    if "data_recebimento" not in erros and dr and dr > hoje:
        erros["data_recebimento"] = "A data de recebimento não pode ser futura."

    if not anexos:                                            # RN02
        erros["anexos"] = "Anexe ao menos um documento (PDF, XML, JPG ou PNG)."
    else:
        for a in anexos:
            if extensao(a.nome_arquivo) not in FORMATOS_ANEXO:
                erros["anexos"] = f"Formato não permitido: {a.nome_arquivo}. Use PDF, XML, JPG ou PNG."
                break
            if a.tamanho_bytes > TAMANHO_MAX_ANEXO:
                erros["anexos"] = f"O arquivo {a.nome_arquivo} passa de 10 MB."
                break

    if "fornecedor" not in erros and "numero_nota" not in erros:   # RN03
        dup = buscar_duplicada(existentes, dados["fornecedor"], dados["numero_nota"])
        if dup:
            erros["numero_nota"] = (f"Já existe a solicitação {dup.protocolo} para a nota "
                                    f"{dup.numero_nota} do fornecedor {dup.fornecedor}.")
    return erros


def normalizar_nota(numero: str) -> str:
    return "".join(ch for ch in (numero or "").upper() if ch.isalnum())


def buscar_duplicada(existentes: list[Solicitacao], fornecedor: str, numero: str) -> Optional[Solicitacao]:
    alvo = normalizar_nota(numero)
    for s in existentes:
        if s.fornecedor == fornecedor and normalizar_nota(s.numero_nota) == alvo:
            return s
    return None


def gerar_protocolo(existentes: list[Solicitacao]) -> str:
    """RN05: SOL-NNNN sequencial."""
    maior = 0
    for s in existentes:
        try:
            maior = max(maior, int(s.protocolo.split("-")[1]))
        except (IndexError, ValueError):
            pass
    return f"SOL-{maior + 1:04d}"


def criar_solicitacao(dados: dict, anexos: list[Anexo], usuario: Usuario,
                      existentes: list[Solicitacao], agora: Optional[datetime] = None) -> Solicitacao:
    """Registra a solicitação (passo 7 do UC03). Assume dados já validados."""
    agora = agora or datetime.now()
    s = Solicitacao(
        protocolo=gerar_protocolo(existentes),
        solicitante=usuario.email,
        fornecedor=dados["fornecedor"], regional=dados["regional"], empresa=dados["empresa"],
        contrato=dados["contrato"].strip(), escopo=dados["escopo"].strip(),
        orcamento=dados["orcamento"], numero_nota=dados["numero_nota"].strip(),
        valor=float(dados["valor"]), data_recebimento=dados["data_recebimento"],
        observacoes=(dados.get("observacoes") or "").strip(), anexos=list(anexos),
        status=AGUARDANDO, data_abertura=agora,
    )
    s.historico.append(Historico(agora, usuario.nome, None, AGUARDANDO, "Solicitação registrada."))  # RN07
    existentes.append(s)
    return s


# ---------------------------------------------------------------------------
# Consulta (UC05, UC06, UC07)
# ---------------------------------------------------------------------------
def visiveis(solicitacoes: list[Solicitacao], usuario: Usuario) -> list[Solicitacao]:
    """RN06: Solicitante vê apenas as próprias; demais perfis veem todas."""
    if usuario.perfil == SOLICITANTE:
        return [s for s in solicitacoes if s.solicitante == usuario.email]
    return list(solicitacoes)


def filtrar(lista: list[Solicitacao], fornecedor: str = "Todos", status: str = "Todos",
            busca: str = "") -> list[Solicitacao]:
    busca_n = (busca or "").strip().upper()
    out = []
    for s in lista:
        if fornecedor != "Todos" and s.fornecedor != fornecedor:
            continue
        if status != "Todos" and s.status != status:
            continue
        if busca_n and busca_n not in s.protocolo.upper() and \
                normalizar_nota(busca_n) not in normalizar_nota(s.numero_nota):
            continue
        out.append(s)
    return sorted(out, key=lambda s: s.protocolo, reverse=True)


def dias_uteis_entre(inicio: date, fim: date) -> int:
    """Quantidade de dias úteis (seg–sex) depois de `inicio` até `fim`, inclusive."""
    if fim <= inicio:
        return 0
    dias, d = 0, inicio
    while d < fim:
        d += timedelta(days=1)
        if d.weekday() < 5:
            dias += 1
    return dias


def em_atraso(s: Solicitacao, hoje: Optional[date] = None) -> bool:
    """RN10: não concluída em até 5 dias úteis após o recebimento."""
    hoje = hoje or date.today()
    return s.status != CONCLUIDA and dias_uteis_entre(s.data_recebimento, hoje) > PRAZO_DIAS_UTEIS


# ---------------------------------------------------------------------------
# Dados de demonstração
# ---------------------------------------------------------------------------
def solicitacoes_iniciais(usuarios: dict[str, Usuario], hoje: Optional[date] = None) -> list[Solicitacao]:
    hoje = hoje or date.today()
    agora = datetime.combine(hoje, datetime.min.time()).replace(hour=9)
    pdf = lambda n: Anexo(n, 120_000)  # noqa: E731
    base = [
        ("SOL-0001", "solicitante@empresa.com", "Alfa Materiais", "Nordeste", "Parque Eólico Serra Azul",
         "4600012345", "Fornecimento de cabos", "OPEX", "NF-1024", 5000.00, 2, EM_ANALISE, ""),
        ("SOL-0002", "solicitante@empresa.com", "Beta Industrial", "Nordeste", "Parque Solar Sertão",
         "4600019876", "Peças de reposição", "CAPEX", "NF-1023", 3200.00, 4, PENDENTE, "Anexar XML da nota fiscal."),
        ("SOL-0003", "solicitante@empresa.com", "Alfa Materiais", "Sudeste", "Unidade Campinas",
         "4600012345", "Fornecimento de cabos", "OPEX", "NF-1019", 8000.00, 15, CONCLUIDA, ""),
        ("SOL-0004", "carlos@empresa.com", "Gama Elétrica", "Sul", "Parque Eólico Litoral Sul",
         "4600033333", "Transformador auxiliar", "CAPEX", "NF-2050", 42750.90, 12, AGUARDANDO, ""),
    ]
    lista = []
    for (prot, sol, forn, reg, emp, ctr, esc, orc, nf, val, dias_atras, status, pend) in base:
        receb = hoje - timedelta(days=dias_atras)
        abertura = agora - timedelta(days=dias_atras)
        s = Solicitacao(prot, sol, forn, reg, emp, ctr, esc, orc, nf, val, receb, "",
                        [pdf(f"{nf.lower()}.pdf")], status, pend, abertura)
        nome_sol = usuarios[sol].nome
        s.historico.append(Historico(abertura, nome_sol, None, AGUARDANDO, "Solicitação registrada."))
        if status != AGUARDANDO:
            s.historico.append(Historico(abertura + timedelta(hours=3), "Bruno Fiscal", AGUARDANDO, EM_ANALISE,
                                         "Análise iniciada."))
        if status == PENDENTE:
            s.historico.append(Historico(abertura + timedelta(days=1), "Bruno Fiscal", EM_ANALISE, PENDENTE, pend))
        if status == CONCLUIDA:
            s.historico.append(Historico(abertura + timedelta(days=2), "Bruno Fiscal", EM_ANALISE, CONCLUIDA,
                                         "Nota lançada no SAP."))
        lista.append(s)
    return lista
