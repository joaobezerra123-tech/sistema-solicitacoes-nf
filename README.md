# Sistema de Solicitações de Notas Fiscais – Protótipo executável

Protótipo da disciplina **Engenharia de Software (2026.2) – UFRN**, Unidade III.
Aluno: João Francisco da Silva Bezerra • Professor: Dr. Hertz Wilton de Castro Lins

**App publicado:** <https://sistema-solicitacoes-nf.streamlit.app/>

O protótipo implementa as Releases 1 e 2 da Matriz GUT:

| Release | Caso de uso | Estória | O que dá para testar |
| --- | --- | --- | --- |
| R1 | UC01 Autenticar-se | EU05 | Login, erro genérico, bloqueio após 5 tentativas, menu por perfil, sair |
| R1 | UC03 + UC04 Cadastrar solicitação com anexos | EU01 | Formulário, validações (RN01–RN04), conferência, protocolo SOL-NNNN (RN05) |
| R1 | UC05 a UC07 Consultar, filtrar, ver detalhes | EU02 | Filtros, visibilidade por perfil (RN06), prazo e atraso (RN10), histórico |
| R2 | UC09 + UC10 Fila de análise | EU03 | Responsável inicia a análise, registra pendência (RN11) ou conclui |
| R2 | UC08 Corrigir solicitação pendente | EU06 | Solicitante responde à pendência e a solicitação volta para a fila |

O painel gerencial (EU04) fica para a Release 3.

## Regra de atraso (RN10)

O Responsável pelo lançamento tem **2 dias úteis** para analisar a solicitação, contados a partir do momento em que ela
entra na fila (cadastro ou reenvio após correção). Passado esse prazo, com status *Aguardando análise* ou *Em análise*,
a solicitação aparece como **em atraso**. Pendentes (aguardando o solicitante) e concluídas não contam prazo.

## Banco de dados

Os dados ficam em um banco **SQLite** (`repositorio.py`), compartilhado por todos os usuários do app:
o que o solicitante cadastra aparece na fila do responsável e na consulta do gestor, em qualquer navegador.
Várias regras são garantidas pelo próprio banco: nota duplicada (RN03), valor positivo (RN04), protocolo sequencial (RN05),
status válidos (RN08) e autor obrigatório no histórico (RN07).

No Streamlit Community Cloud, os arquivos gravados pelo app são apagados quando ele reinicia. Nesse caso o banco é
recriado com os dados de demonstração. Na versão final, a mesma estrutura de tabelas vai para PostgreSQL.

## Usuários de demonstração

| Perfil | E-mail | Senha |
| --- | --- | --- |
| Solicitante | solicitante@empresa.com | Solic@2026 |
| Solicitante (outro) | carlos@empresa.com | Carlos@2026 |
| Responsável pelo lançamento | responsavel@empresa.com | Resp@2026 |
| Gestor | gestor@empresa.com | Gest@2026 |

## Executar no computador

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    |    Linux/Mac: source .venv/bin/activate
pip install -r requirements.txt
streamlit run app.py
```

Testes das regras de negócio e do banco (CT01–CT14 do documento):

```bash
pip install pytest
python -m pytest -q
```

## Estrutura

```
app.py              # telas (Streamlit)
regras.py           # classes de domínio e regras de negócio RN01–RN11 (sem Streamlit e sem banco)
repositorio.py      # banco de dados SQLite: tabelas derivadas do diagrama de classes
test_regras.py      # testes automatizados
requirements.txt
.streamlit/config.toml
```

A separação em três camadas (telas, regras e dados) permite testar as regras sem abrir a interface
e trocar o SQLite por PostgreSQL sem mexer nas telas nem nas regras.
