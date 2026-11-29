"""Regras de negócio e modelo de domínio do protótipo.

Este módulo não depende do Streamlit nem do banco de dados, para que as regras
possam ser testadas isoladamente (ver test_regras.py). Os identificadores RNxx
seguem o Documento de Requisitos.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Optional

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None

# ---------------------------------------------------------------------------
# Constantes de domínio
# ---------------------------------------------------------------------------
SOLICITANTE = "Solicitante"
RESPONSAVEL = "Responsável pelo lançamento"
GESTOR = "Gestor"
PERFIS = [SOLICITANTE, RESPONSAVEL, GESTOR]

AGUARDANDO = "Aguardando análise"
EM_ANALISE = "Em análise"
PENDENTE = "Pendente"
CONCLUIDA = "Concluída"
STATUS = [AGUARDANDO, EM_ANALISE, PENDENTE, CONCLUIDA]
STATUS_COM_RESPONSAVEL = (AGUARDANDO, EM_ANALISE)   # contam prazo (RN10)

# RN08: transições que o Responsável pode fazer.
# Pendente -> Em análise acontece somente pela correção do Solicitante (UC08).
TRANSICOES_RESPONSAVEL = {
    AGUARDANDO: (EM_ANALISE,),
    EM_ANALISE: (PENDENTE, CONCLUIDA),
}

MAX_TENTATIVAS = 5                    # RN09
MINUTOS_BLOQUEIO = 15                 # RN09
FORMATOS_ANEXO = {"pdf", "xml", "jpg", "jpeg", "png"}   # RN02
TAMANHO_MAX_ANEXO = 10 * 1024 * 1024  # RN02 (10 MB)
PRAZO_ANALISE_DIAS_UTEIS = 2          # RN10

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


class RegraViolada(Exception):
    """Uma regra de negócio impediu a operação; a mensagem é exibida ao usuário."""


def agora() -> datetime:
    """Data e hora de Brasília (o servidor do Streamlit Cloud roda em UTC)."""
    if ZoneInfo is not None:
        try:
            return datetime.now(ZoneInfo("America/Sao_Paulo")).replace(tzinfo=None, microsecond=0)
        except Exception:
            pass
    return (datetime.now(timezone.utc) - timedelta(hours=3)).replace(tzinfo=None, microsecond=0)


# ---------------------------------------------------------------------------
# Classes de domínio (ver diagrama de classes)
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
    id: Optional[int] = None          # preenchido pelo banco


@dataclass
class Historico:
    data_hora: datetime
    autor: str                        # nome exibido
    autor_email: str
    status_anterior: Optional[str]
    status_novo: str
    comentario: str
    id: Optional[int] = None


@dataclass
class Pendencia:
    descricao: str
    data_abertura: datetime
    data_resolucao: Optional[datetime] = None
    id: Optional[int] = None

    @property
    def resolvida(self) -> bool:
        return self.data_resolucao is not None


@dataclass
class Solicitacao:
    protocolo: str
    solicitante: str                  # e-mail de quem abriu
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
    data_abertura: datetime = field(default_factory=agora)
    entrada_fila: Optional[datetime] = None   # quando entrou (ou voltou) para o Responsável
    responsavel: Optional[str] = None         # e-mail do Responsável que analisa
    historico: list[Historico] = field(default_factory=list)
    pendencias: list[Pendencia] = field(default_factory=list)
    id: Optional[int] = None

    def __post_init__(self):
        if self.entrada_fila is None:
            self.entrada_fila = self.data_abertura

    @property
    def pendencia(self) -> str:
        """Descrição da pendência em aberto (vazio se não houver)."""
        abertas = [p for p in self.pendencias if not p.resolvida]
        return abertas[-1].descricao if abertas else ""


# ---------------------------------------------------------------------------
# Autenticação (UC01, RN09)
# ---------------------------------------------------------------------------
_SAL = "eng-soft-2026"


def hash_senha(senha: str) -> str:
    """Protótipo: SHA-256 com sal. Na versão final: bcrypt (ver documento)."""
    return hashlib.sha256((_SAL + senha).encode("utf-8")).hexdigest()


USUARIOS_DEMO = [
    ("solicitante@empresa.com", "Ana Souza", SOLICITANTE, "Solic@2026"),
    ("carlos@empresa.com", "Carlos Lima", SOLICITANTE, "Carlos@2026"),
    ("responsavel@empresa.com", "Bruno Fiscal", RESPONSAVEL, "Resp@2026"),
    ("gestor@empresa.com", "Gabriela Gestora", GESTOR, "Gest@2026"),
]


def usuarios_iniciais() -> dict[str, Usuario]:
    return {e: Usuario(e, n, p, hash_senha(s)) for e, n, p, s in USUARIOS_DEMO}


MSG_INVALIDO = "E-mail ou senha inválidos."


def normalizar_email(email: str) -> str:
    return (email or "").strip().lower()


def autenticar(usuarios: dict[str, Usuario], email: str, senha: str,
               momento: Optional[datetime] = None) -> tuple[Optional[Usuario], str]:
    """Retorna (usuario, "") em caso de sucesso ou (None, mensagem).

    Altera o contador de tentativas do usuário; quem chama deve salvá-lo.
    """
    momento = momento or agora()
    u = usuarios.get(normalizar_email(email))
    if u is None:
        return None, MSG_INVALIDO              # mensagem genérica
    if u.bloqueado_ate and momento < u.bloqueado_ate:
        minutos = int((u.bloqueado_ate - momento).total_seconds() // 60) + 1
        return None, f"Acesso bloqueado por excesso de tentativas. Tente novamente em {minutos} min."
    if not u.ativo:
        return None, "Acesso desativado. Procure o administrador do sistema."
    if hash_senha(senha or "") != u.senha_hash:
        u.tentativas_falhas += 1
        if u.tentativas_falhas >= MAX_TENTATIVAS:
            u.bloqueado_ate = momento + timedelta(minutes=MINUTOS_BLOQUEIO)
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
        return ["Início", "Fila de análise", "Consultar solicitações"]
    if perfil == GESTOR:
        return ["Início", "Consultar solicitações", "Painel gerencial"]
    return ["Início"]


# ---------------------------------------------------------------------------
# Cadastro de solicitação (UC03, UC04)
# ---------------------------------------------------------------------------
def extensao(nome: str) -> str:
    return nome.rsplit(".", 1)[-1].lower() if "." in nome else ""


def validar_anexos(anexos: list[Anexo], obrigatorio: bool = True) -> Optional[str]:
    """RN02. Retorna a mensagem de erro ou None."""
    if not anexos:
        return "Anexe ao menos um documento (PDF, XML, JPG ou PNG)." if obrigatorio else None
    for a in anexos:
        if extensao(a.nome_arquivo) not in FORMATOS_ANEXO:
            return f"Formato não permitido: {a.nome_arquivo}. Use PDF, XML, JPG ou PNG."
        if a.tamanho_bytes > TAMANHO_MAX_ANEXO:
            return f"O arquivo {a.nome_arquivo} passa de 10 MB."
    return None


def validar_solicitacao(dados: dict, anexos: list[Anexo], existentes: list[Solicitacao],
                        hoje: Optional[date] = None) -> dict[str, str]:
    """Aplica RN01 a RN04. Retorna {campo: mensagem}; vazio = válido."""
    hoje = hoje or agora().date()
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

    msg = validar_anexos(anexos)                              # RN02
    if msg:
        erros["anexos"] = msg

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
    """RN05: SOL-NNNN sequencial (no banco, vem da chave AUTOINCREMENT)."""
    maior = 0
    for s in existentes:
        try:
            maior = max(maior, int(s.protocolo.split("-")[1]))
        except (IndexError, ValueError):
            pass
    return f"SOL-{maior + 1:04d}"


def protocolo_por_id(id_: int) -> str:
    return f"SOL-{id_:04d}"


def montar_solicitacao(dados: dict, anexos: list[Anexo], usuario: Usuario,
                       momento: Optional[datetime] = None) -> Solicitacao:
    """Cria o objeto da solicitação (passo 7 do UC03), ainda sem protocolo."""
    momento = momento or agora()
    s = Solicitacao(
        protocolo="",
        solicitante=usuario.email,
        fornecedor=dados["fornecedor"], regional=dados["regional"], empresa=dados["empresa"],
        contrato=dados["contrato"].strip(), escopo=dados["escopo"].strip(),
        orcamento=dados["orcamento"], numero_nota=dados["numero_nota"].strip(),
        valor=float(dados["valor"]), data_recebimento=dados["data_recebimento"],
        observacoes=(dados.get("observacoes") or "").strip(), anexos=list(anexos),
        status=AGUARDANDO, data_abertura=momento, entrada_fila=momento,
    )
    s.historico.append(Historico(momento, usuario.nome, usuario.email, None, AGUARDANDO,
                                 "Solicitação registrada."))           # RN07
    return s


def criar_solicitacao(dados: dict, anexos: list[Anexo], usuario: Usuario,
                      existentes: list[Solicitacao], momento: Optional[datetime] = None) -> Solicitacao:
    """Versão em memória (usada nos testes): monta, numera e adiciona à lista."""
    s = montar_solicitacao(dados, anexos, usuario, momento)
    s.protocolo = gerar_protocolo(existentes)
    existentes.append(s)
    return s


# ---------------------------------------------------------------------------
# Análise pelo Responsável (UC09, UC10) e correção pelo Solicitante (UC08)
# ---------------------------------------------------------------------------
TEXTO_PADRAO = {EM_ANALISE: "Análise iniciada.", CONCLUIDA: "Nota lançada no SAP."}


def atualizar_status(s: Solicitacao, novo: str, usuario: Usuario, comentario: str = "",
                     momento: Optional[datetime] = None) -> None:
    """UC10: o Responsável muda o status (RN07, RN08, RN11)."""
    if usuario.perfil != RESPONSAVEL:
        raise RegraViolada("Apenas o Responsável pelo lançamento pode alterar o status (RN07).")
    if novo not in TRANSICOES_RESPONSAVEL.get(s.status, ()):
        raise RegraViolada(f"Não é permitido passar de “{s.status}” para “{novo}” (RN08).")
    comentario = (comentario or "").strip()
    if novo == PENDENTE and not comentario:
        raise RegraViolada("Descreva a pendência para o solicitante (RN11).")
    momento = momento or agora()
    anterior = s.status
    s.status = novo
    s.responsavel = usuario.email
    if novo == PENDENTE:
        s.pendencias.append(Pendencia(comentario, momento))
    s.historico.append(Historico(momento, usuario.nome, usuario.email, anterior, novo,
                                 comentario or TEXTO_PADRAO.get(novo, "")))


def reenviar_correcao(s: Solicitacao, usuario: Usuario, comentario: str, novos_anexos: list[Anexo],
                      momento: Optional[datetime] = None) -> None:
    """UC08: o Solicitante responde à pendência e a solicitação volta para a fila."""
    if usuario.perfil != SOLICITANTE or s.solicitante != usuario.email:
        raise RegraViolada("Apenas o solicitante que abriu a solicitação pode corrigi-la (RN06).")
    if s.status != PENDENTE:
        raise RegraViolada("Só é possível corrigir solicitações com status “Pendente”.")
    comentario = (comentario or "").strip()
    if not comentario:
        raise RegraViolada("Descreva o que foi corrigido.")
    msg = validar_anexos(novos_anexos, obrigatorio=False)
    if msg:
        raise RegraViolada(msg)
    momento = momento or agora()
    for p in s.pendencias:
        if not p.resolvida:
            p.data_resolucao = momento
    s.anexos.extend(novos_anexos)
    s.status = EM_ANALISE
    s.entrada_fila = momento                                  # o prazo recomeça (RN10)
    s.historico.append(Historico(momento, usuario.nome, usuario.email, PENDENTE, EM_ANALISE,
                                 f"Correção enviada: {comentario}"))


# ---------------------------------------------------------------------------
# Prazo e atraso (RN10)
# ---------------------------------------------------------------------------
def somar_dias_uteis(inicio: datetime, dias: int) -> datetime:
    """Soma dias úteis (seg–sex), mantendo o horário. Feriados não são considerados."""
    d, contados = inicio, 0
    while contados < dias:
        d += timedelta(days=1)
        if d.weekday() < 5:
            contados += 1
    return d


def prazo_analise(s: Solicitacao) -> Optional[datetime]:
    """Prazo do Responsável: 2 dias úteis após a entrada na fila. None se não está com ele."""
    if s.status not in STATUS_COM_RESPONSAVEL:
        return None
    return somar_dias_uteis(s.entrada_fila, PRAZO_ANALISE_DIAS_UTEIS)


def em_atraso(s: Solicitacao, momento: Optional[datetime] = None) -> bool:
    """RN10: está com o Responsável e passou do prazo de análise."""
    prazo = prazo_analise(s)
    return prazo is not None and (momento or agora()) > prazo


# ---------------------------------------------------------------------------
# Consulta (UC05, UC06, UC07) e fila (UC09)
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


def fila_de_analise(solicitacoes: list[Solicitacao]) -> list[Solicitacao]:
    """UC09: solicitações com o Responsável, as de prazo mais curto primeiro."""
    fila = [s for s in solicitacoes if s.status in STATUS_COM_RESPONSAVEL]
    return sorted(fila, key=lambda s: prazo_analise(s))


# ---------------------------------------------------------------------------
# Dados de demonstração
# ---------------------------------------------------------------------------
def solicitacoes_iniciais(usuarios: dict[str, Usuario], momento: Optional[datetime] = None) -> list[Solicitacao]:
    """Cinco solicitações de exemplo, com datas relativas ao momento da criação do banco."""
    momento = (momento or agora()).replace(second=0)
    resp = usuarios["responsavel@empresa.com"]
    base = [
        # protocolo, solicitante, fornecedor, regional, empresa, contrato, escopo, orçamento, nota, valor,
        # horas desde a abertura, status final
        ("SOL-0001", "solicitante@empresa.com", "Alfa Materiais", "Nordeste", "Parque Eólico Serra Azul",
         "4600012345", "Fornecimento de cabos", "OPEX", "NF-1024", 5000.00, 26, EM_ANALISE),
        ("SOL-0002", "solicitante@empresa.com", "Beta Industrial", "Nordeste", "Parque Solar Sertão",
         "4600019876", "Peças de reposição", "CAPEX", "NF-1023", 3200.00, 4 * 24, PENDENTE),
        ("SOL-0003", "solicitante@empresa.com", "Alfa Materiais", "Sudeste", "Unidade Campinas",
         "4600012345", "Fornecimento de cabos", "OPEX", "NF-1019", 8000.00, 15 * 24, CONCLUIDA),
        ("SOL-0004", "carlos@empresa.com", "Gama Elétrica", "Sul", "Parque Eólico Litoral Sul",
         "4600033333", "Transformador auxiliar", "CAPEX", "NF-2050", 42750.90, 6 * 24, AGUARDANDO),
        ("SOL-0005", "carlos@empresa.com", "Delta Ferragens", "Sudeste", "Parque Solar Vale Verde",
         "4600044444", "Ferragens para estrutura", "OPEX", "NF-3301", 1890.00, 3, AGUARDANDO),
    ]
    lista = []
    for (prot, sol, forn, reg, emp, ctr, esc, orc, nf, val, horas, status) in base:
        abertura = momento - timedelta(hours=horas)
        sol_u = usuarios[sol]
        s = Solicitacao(prot, sol, forn, reg, emp, ctr, esc, orc, nf, val,
                        (abertura - timedelta(days=1)).date(), "",
                        [Anexo(f"{nf.lower()}.pdf", 120_000)], AGUARDANDO, abertura)
        s.historico.append(Historico(abertura, sol_u.nome, sol_u.email, None, AGUARDANDO,
                                     "Solicitação registrada."))
        if status != AGUARDANDO:
            atualizar_status(s, EM_ANALISE, resp, momento=abertura + timedelta(hours=2))
        if status == PENDENTE:
            atualizar_status(s, PENDENTE, resp, "Anexar o XML da nota fiscal.",
                             momento=abertura + timedelta(hours=20))
        if status == CONCLUIDA:
            atualizar_status(s, CONCLUIDA, resp, momento=abertura + timedelta(days=1))
        lista.append(s)
    return lista
