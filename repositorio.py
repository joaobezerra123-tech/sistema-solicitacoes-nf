"""Persistência em banco de dados relacional (SQLite no protótipo).

As tabelas seguem o diagrama de classes de domínio. Várias regras de negócio
são garantidas pelo próprio banco (restrições UNIQUE, CHECK e chaves
estrangeiras), mesmo com mais de uma pessoa usando o sistema ao mesmo tempo.

Para usar PostgreSQL na versão final, basta reescrever esta camada (ou trocar
o driver): app.py e regras.py não mudam.
"""
from __future__ import annotations

import os
import sqlite3
from contextlib import closing
from datetime import date, datetime
from typing import Optional

import regras as r

CAMINHO_PADRAO = os.environ.get(
    "NF_DB", os.path.join(os.path.dirname(os.path.abspath(__file__)), "dados.db"))

_lista = lambda valores: ", ".join(f"'{v}'" for v in valores)  # noqa: E731

ESQUEMA = f"""
CREATE TABLE IF NOT EXISTS usuario (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    nome              TEXT    NOT NULL,
    email             TEXT    NOT NULL UNIQUE,
    senha_hash        TEXT    NOT NULL,
    perfil            TEXT    NOT NULL CHECK (perfil IN ({_lista(r.PERFIS)})),
    ativo             INTEGER NOT NULL DEFAULT 1,
    tentativas_falhas INTEGER NOT NULL DEFAULT 0,
    bloqueado_ate     TEXT
);

CREATE TABLE IF NOT EXISTS fornecedor (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    razao_social TEXT NOT NULL UNIQUE,
    cnpj         TEXT UNIQUE
);

CREATE TABLE IF NOT EXISTS regional (
    id   INTEGER PRIMARY KEY AUTOINCREMENT,
    nome TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS empresa_parque (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    nome        TEXT    NOT NULL UNIQUE,
    regional_id INTEGER NOT NULL REFERENCES regional(id)
);

CREATE TABLE IF NOT EXISTS contrato_sap (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    numero        TEXT    NOT NULL,
    escopo        TEXT    NOT NULL,
    fornecedor_id INTEGER NOT NULL REFERENCES fornecedor(id),
    UNIQUE (fornecedor_id, numero)
);

-- Solicitacao + NotaFiscal (composição 1 para 1: mesma tabela)
CREATE TABLE IF NOT EXISTS solicitacao (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,           -- RN05: gera o protocolo
    protocolo        TEXT    UNIQUE,
    solicitante_id   INTEGER NOT NULL REFERENCES usuario(id),
    responsavel_id   INTEGER REFERENCES usuario(id),
    fornecedor_id    INTEGER NOT NULL REFERENCES fornecedor(id),
    contrato_id      INTEGER NOT NULL REFERENCES contrato_sap(id),
    empresa_id       INTEGER NOT NULL REFERENCES empresa_parque(id),
    orcamento        TEXT    NOT NULL CHECK (orcamento IN ('OPEX', 'CAPEX')),
    numero_nota      TEXT    NOT NULL,
    nota_normalizada TEXT    NOT NULL,
    valor_total      REAL    NOT NULL CHECK (valor_total > 0),        -- RN04
    data_recebimento TEXT    NOT NULL,
    observacoes      TEXT,
    status           TEXT    NOT NULL CHECK (status IN ({_lista(r.STATUS)})),  -- RN08
    data_abertura    TEXT    NOT NULL,
    entrada_fila     TEXT    NOT NULL,                                -- RN10
    UNIQUE (fornecedor_id, nota_normalizada)                          -- RN03
);

CREATE TABLE IF NOT EXISTS anexo (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    solicitacao_id INTEGER NOT NULL REFERENCES solicitacao(id) ON DELETE CASCADE,
    nome_arquivo   TEXT    NOT NULL,
    tamanho_bytes  INTEGER NOT NULL CHECK (tamanho_bytes <= {r.TAMANHO_MAX_ANEXO}),  -- RN02
    conteudo       BLOB,
    data_envio     TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS pendencia (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    solicitacao_id INTEGER NOT NULL REFERENCES solicitacao(id) ON DELETE CASCADE,
    descricao      TEXT    NOT NULL CHECK (length(trim(descricao)) > 0),           -- RN11
    data_abertura  TEXT    NOT NULL,
    data_resolucao TEXT
);

CREATE TABLE IF NOT EXISTS historico_andamento (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    solicitacao_id  INTEGER NOT NULL REFERENCES solicitacao(id) ON DELETE CASCADE,
    autor_id        INTEGER NOT NULL REFERENCES usuario(id),                        -- RN07
    data_hora       TEXT    NOT NULL,
    status_anterior TEXT,
    status_novo     TEXT    NOT NULL,
    comentario      TEXT
);

CREATE INDEX IF NOT EXISTS ix_solicitacao_status      ON solicitacao(status);
CREATE INDEX IF NOT EXISTS ix_solicitacao_fornecedor  ON solicitacao(fornecedor_id);
CREATE INDEX IF NOT EXISTS ix_solicitacao_solicitante ON solicitacao(solicitante_id);
CREATE INDEX IF NOT EXISTS ix_historico_solicitacao   ON historico_andamento(solicitacao_id);
"""


def _txt(v) -> Optional[str]:
    return v.isoformat() if isinstance(v, (date, datetime)) else v


def _dt(v: Optional[str]) -> Optional[datetime]:
    return datetime.fromisoformat(v) if v else None


class Repositorio:
    def __init__(self, caminho: str = CAMINHO_PADRAO, momento: Optional[datetime] = None):
        self.caminho = caminho
        with closing(self._conectar()) as c:
            c.executescript(ESQUEMA)
            c.execute("BEGIN IMMEDIATE")
            vazio = c.execute("SELECT COUNT(*) FROM usuario").fetchone()[0] == 0
            if vazio:
                self._popular(c, momento)
            c.commit()

    # -- infraestrutura -----------------------------------------------------
    def _conectar(self) -> sqlite3.Connection:
        c = sqlite3.connect(self.caminho, timeout=10, isolation_level=None)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys = ON")
        return c

    def _popular(self, c: sqlite3.Connection, momento: Optional[datetime]) -> None:
        usuarios = r.usuarios_iniciais()
        for u in usuarios.values():
            c.execute("INSERT INTO usuario (nome, email, senha_hash, perfil) VALUES (?, ?, ?, ?)",
                      (u.nome, u.email, u.senha_hash, u.perfil))
        for i, nome in enumerate(r.FORNECEDORES, start=1):
            c.execute("INSERT INTO fornecedor (razao_social, cnpj) VALUES (?, ?)",
                      (nome, f"00.000.000/000{i}-0{i}"))
        for regional, empresas in r.EMPRESAS_POR_REGIONAL.items():
            rid = c.execute("INSERT INTO regional (nome) VALUES (?)", (regional,)).lastrowid
            for e in empresas:
                c.execute("INSERT INTO empresa_parque (nome, regional_id) VALUES (?, ?)", (e, rid))
        for s in r.solicitacoes_iniciais(usuarios, momento):
            self._inserir(c, s)

    @staticmethod
    def _id(c, tabela: str, coluna: str, valor) -> int:
        row = c.execute(f"SELECT id FROM {tabela} WHERE {coluna} = ?", (valor,)).fetchone()
        if row is None:
            raise r.RegraViolada(f"{coluna} não encontrado: {valor}")
        return row["id"]

    # -- usuários -----------------------------------------------------------
    def _usuario(self, row) -> r.Usuario:
        return r.Usuario(row["email"], row["nome"], row["perfil"], row["senha_hash"], bool(row["ativo"]),
                         row["tentativas_falhas"], _dt(row["bloqueado_ate"]))

    def listar_usuarios(self) -> dict[str, r.Usuario]:
        with closing(self._conectar()) as c:
            return {row["email"]: self._usuario(row) for row in c.execute("SELECT * FROM usuario")}

    def obter_usuario(self, email: str) -> Optional[r.Usuario]:
        with closing(self._conectar()) as c:
            row = c.execute("SELECT * FROM usuario WHERE email = ?", (r.normalizar_email(email),)).fetchone()
            return self._usuario(row) if row else None

    def salvar_usuario(self, u: r.Usuario) -> None:
        """Grava o contador de tentativas e o bloqueio (RN09)."""
        with closing(self._conectar()) as c:
            c.execute("UPDATE usuario SET ativo = ?, tentativas_falhas = ?, bloqueado_ate = ? WHERE email = ?",
                      (int(u.ativo), u.tentativas_falhas, _txt(u.bloqueado_ate), u.email))

    # -- cadastros de apoio -------------------------------------------------
    def listar_fornecedores(self) -> list[str]:
        with closing(self._conectar()) as c:
            return [row[0] for row in c.execute("SELECT razao_social FROM fornecedor ORDER BY razao_social")]

    def empresas_por_regional(self) -> dict[str, list[str]]:
        with closing(self._conectar()) as c:
            out: dict[str, list[str]] = {}
            for row in c.execute("""SELECT g.nome AS regional, e.nome AS empresa
                                    FROM empresa_parque e JOIN regional g ON g.id = e.regional_id
                                    ORDER BY g.nome, e.nome"""):
                out.setdefault(row["regional"], []).append(row["empresa"])
            return out

    # -- solicitações -------------------------------------------------------
    def listar_solicitacoes(self) -> list[r.Solicitacao]:
        """Todas as solicitações, com anexos (sem o conteúdo), pendências e histórico."""
        with closing(self._conectar()) as c:
            linhas = c.execute("""
                SELECT s.*, us.email AS solicitante_email, ur.email AS responsavel_email,
                       f.razao_social AS fornecedor, ct.numero AS contrato, ct.escopo AS escopo,
                       e.nome AS empresa, g.nome AS regional
                FROM solicitacao s
                JOIN usuario us        ON us.id = s.solicitante_id
                LEFT JOIN usuario ur   ON ur.id = s.responsavel_id
                JOIN fornecedor f      ON f.id = s.fornecedor_id
                JOIN contrato_sap ct   ON ct.id = s.contrato_id
                JOIN empresa_parque e  ON e.id = s.empresa_id
                JOIN regional g        ON g.id = e.regional_id
                ORDER BY s.id""").fetchall()
            anexos, pendencias, historicos = {}, {}, {}
            for a in c.execute("SELECT id, solicitacao_id, nome_arquivo, tamanho_bytes FROM anexo ORDER BY id"):
                anexos.setdefault(a["solicitacao_id"], []).append(
                    r.Anexo(a["nome_arquivo"], a["tamanho_bytes"], b"", a["id"]))
            for p in c.execute("SELECT * FROM pendencia ORDER BY id"):
                pendencias.setdefault(p["solicitacao_id"], []).append(
                    r.Pendencia(p["descricao"], _dt(p["data_abertura"]), _dt(p["data_resolucao"]), p["id"]))
            for h in c.execute("""SELECT h.*, u.nome, u.email FROM historico_andamento h
                                  JOIN usuario u ON u.id = h.autor_id ORDER BY h.id"""):
                historicos.setdefault(h["solicitacao_id"], []).append(
                    r.Historico(_dt(h["data_hora"]), h["nome"], h["email"], h["status_anterior"],
                                h["status_novo"], h["comentario"] or "", h["id"]))
        out = []
        for s in linhas:
            out.append(r.Solicitacao(
                protocolo=s["protocolo"], solicitante=s["solicitante_email"], fornecedor=s["fornecedor"],
                regional=s["regional"], empresa=s["empresa"], contrato=s["contrato"], escopo=s["escopo"],
                orcamento=s["orcamento"], numero_nota=s["numero_nota"], valor=s["valor_total"],
                data_recebimento=date.fromisoformat(s["data_recebimento"]), observacoes=s["observacoes"] or "",
                anexos=anexos.get(s["id"], []), status=s["status"], data_abertura=_dt(s["data_abertura"]),
                entrada_fila=_dt(s["entrada_fila"]), responsavel=s["responsavel_email"],
                historico=historicos.get(s["id"], []), pendencias=pendencias.get(s["id"], []), id=s["id"]))
        return out

    def conteudo_anexo(self, anexo_id: int) -> bytes:
        with closing(self._conectar()) as c:
            row = c.execute("SELECT conteudo FROM anexo WHERE id = ?", (anexo_id,)).fetchone()
            return bytes(row[0]) if row and row[0] is not None else b""

    def inserir_solicitacao(self, s: r.Solicitacao) -> r.Solicitacao:
        """Grava uma nova solicitação e preenche id e protocolo (RN05)."""
        with closing(self._conectar()) as c:
            try:
                c.execute("BEGIN IMMEDIATE")
                self._inserir(c, s)
                c.commit()
            except sqlite3.IntegrityError as e:
                c.rollback()
                if "nota_normalizada" in str(e):
                    raise r.RegraViolada(
                        f"Já existe uma solicitação para a nota {s.numero_nota} do fornecedor {s.fornecedor} (RN03).")
                raise
        return s

    def _inserir(self, c: sqlite3.Connection, s: r.Solicitacao) -> None:
        forn_id = self._id(c, "fornecedor", "razao_social", s.fornecedor)
        c.execute("""INSERT INTO contrato_sap (numero, escopo, fornecedor_id) VALUES (?, ?, ?)
                     ON CONFLICT (fornecedor_id, numero) DO UPDATE SET escopo = excluded.escopo""",
                  (s.contrato, s.escopo, forn_id))
        contrato_id = c.execute("SELECT id FROM contrato_sap WHERE fornecedor_id = ? AND numero = ?",
                                (forn_id, s.contrato)).fetchone()["id"]
        cur = c.execute("""
            INSERT INTO solicitacao (solicitante_id, responsavel_id, fornecedor_id, contrato_id, empresa_id,
                                     orcamento, numero_nota, nota_normalizada, valor_total, data_recebimento,
                                     observacoes, status, data_abertura, entrada_fila)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (self._id(c, "usuario", "email", s.solicitante),
             self._id(c, "usuario", "email", s.responsavel) if s.responsavel else None,
             forn_id, contrato_id, self._id(c, "empresa_parque", "nome", s.empresa),
             s.orcamento, s.numero_nota, r.normalizar_nota(s.numero_nota), s.valor, _txt(s.data_recebimento),
             s.observacoes, s.status, _txt(s.data_abertura), _txt(s.entrada_fila)))
        s.id = cur.lastrowid
        s.protocolo = r.protocolo_por_id(s.id)
        c.execute("UPDATE solicitacao SET protocolo = ? WHERE id = ?", (s.protocolo, s.id))
        self._gravar_filhos(c, s)

    def salvar_andamento(self, s: r.Solicitacao) -> None:
        """Grava mudança de status, responsável, prazo, novos anexos, pendências e histórico."""
        with closing(self._conectar()) as c:
            c.execute("BEGIN IMMEDIATE")
            c.execute("UPDATE solicitacao SET status = ?, responsavel_id = ?, entrada_fila = ? WHERE id = ?",
                      (s.status, self._id(c, "usuario", "email", s.responsavel) if s.responsavel else None,
                       _txt(s.entrada_fila), s.id))
            self._gravar_filhos(c, s)
            c.commit()

    def _gravar_filhos(self, c: sqlite3.Connection, s: r.Solicitacao) -> None:
        for a in s.anexos:
            if a.id is None:
                a.id = c.execute("""INSERT INTO anexo (solicitacao_id, nome_arquivo, tamanho_bytes, conteudo, data_envio)
                                    VALUES (?, ?, ?, ?, ?)""",
                                 (s.id, a.nome_arquivo, a.tamanho_bytes, a.conteudo or None,
                                  _txt(r.agora()))).lastrowid
        for p in s.pendencias:
            if p.id is None:
                p.id = c.execute("""INSERT INTO pendencia (solicitacao_id, descricao, data_abertura, data_resolucao)
                                    VALUES (?, ?, ?, ?)""",
                                 (s.id, p.descricao, _txt(p.data_abertura), _txt(p.data_resolucao))).lastrowid
            else:
                c.execute("UPDATE pendencia SET data_resolucao = ? WHERE id = ?", (_txt(p.data_resolucao), p.id))
        for h in s.historico:
            if h.id is None:
                h.id = c.execute("""INSERT INTO historico_andamento
                                    (solicitacao_id, autor_id, data_hora, status_anterior, status_novo, comentario)
                                    VALUES (?, ?, ?, ?, ?, ?)""",
                                 (s.id, self._id(c, "usuario", "email", h.autor_email), _txt(h.data_hora),
                                  h.status_anterior, h.status_novo, h.comentario)).lastrowid
