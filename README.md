# God Eater Resurrection — Tradução PT-BR

Ferramentas para traduzir God Eater Resurrection (PC/Steam) para português:
extração do texto do jogo para um banco SQLite, interface web para traduzir e
revisar, gravação de volta nos arquivos do jogo e geração de um mod que outros
jogadores instalam na própria cópia.

## Requisitos

- Python 3.10+ e as dependências: `pip install -r requirements.txt`
- Interface web: `python app.py` → http://localhost:5000
- Tradução automática (opcional): DeepL Free, com a chave na variável de
  ambiente `DEEPL_API_KEY`

O jogo deve estar configurado em **inglês**: a tradução ocupa o lugar do
texto em inglês.

## Onde fica o texto do jogo

| Origem | O que tem | Como é traduzido |
|---|---|---|
| `bin.qpck` → `.pres` → BLZ4 → `.tr2` | diálogos, menus, legendas, tutoriais | aba **bin.qpck**; `pres-*` |
| `bin.qpck` → `.pres` → BLZ4 → `.kst` | missões (nome/descrição), habilidades e efeitos, descrição de itens | aba **bin.qpck**; `kst-*` |
| `data.qpck` (`.tr2` direto) | itens/armas (showpiece), enciclopédia NORN | aba **data.qpck**; `data-*` |
| `GER.exe` | menus do PC, opções, ajudas de rodapé, falas curtas de combate | aba **GER.exe**; `exe-*` |
| texturas do `bin.qpck` | menu inicial e menu de opções (texto desenhado) | `textures_ptbr/`; `tex-*` |

## Outros jogos (GE2 Rage Burst)

Cada jogo tem seu perfil (`game_profile.py`) e seu próprio banco
(`translations.db` para o GER, `translations_ge2rb.db` para o GE2RB). Escolha com
`python main.py --jogo ge2rb <comando>` ou com a variável `TRANSLATE_GAME=ge2rb`
(vale também para `python app.py`). Os comandos são os mesmos abaixo, trocando
`GER.exe` por `GE2RB.exe` e usando pastas de trabalho separadas.

## Fluxo de trabalho

```bash
# 1. Extrair para pastas de trabalho e importar no banco (uma vez)
python main.py pres-extract "C:\...\bin.qpck" "C:\...\Arquivos Extraidos"
python main.py pres-import "C:\...\Arquivos Extraidos"
python main.py data-extract "C:\...\data.qpck" data_en
python main.py data-import data_en
python main.py kst-extract "C:\...in.qpck" kst_en
python main.py kst-import kst_en
python main.py exe-import "C:\...\GER.exe"

# 2. Traduzir e marcar como revisado na interface web
#    (opcional: python main.py mt-run para tradução automática pendente de revisão)

# 3. Gravar no jogo (jogo FECHADO). Na interface: "🚀 Aplicar no jogo" (bin/data).
python main.py pres-apply "C:\...\bin.qpck" "C:\...\Arquivos Extraidos"
python main.py kst-apply "C:\...in.qpck" kst_en
python main.py data-apply "C:\...\data.qpck" data_en
python main.py exe-apply "C:\...\GER.exe"
```

Só arquivos **revisados** são gravados (`--sem-revisao` ignora isso no
`data-apply`/`exe-apply`). Cada apply só acrescenta dados ao fim do `.qpck` e
guarda um arquivo de undo:

```bash
python main.py pres-revert "C:\...\bin.qpck" "C:\...\Arquivos Extraidos\undo_bin.json"
python main.py kst-revert "C:\...in.qpck" kst_en/undo_kst.json
python main.py data-revert "C:\...\data.qpck" data_en/undo_data.json
python main.py exe-revert "C:\...\GER.exe"
python main.py qpck-compact "C:\...\bin.qpck"   # remove o espaço morto dos patches
```

Se a Steam atualizar o jogo ou "verificar os arquivos", tudo volta ao
original: basta aplicar de novo.

### Texto do `GER.exe`

Parte do texto está compilada no próprio executável (~2600 linhas). Cada linha
é um array estático de 6 ponteiros `[EN, FR, IT, DE, ES, RU]` para strings
UTF-8. O `exe-apply` grava o texto PT-BR numa seção nova (`.ptbr`) e
redireciona só o ponteiro EN de cada linha traduzida, sem limite de tamanho
por linha e sem DLL. O original fica em `GER.exe.orig`, e todo `exe-apply`
parte dele.

Marcadores como `%d`/`%s` precisam ser mantidos: linhas que os perdem são
rejeitadas. Para descobrir se um texto da tela vem do exe,
`exe-apply --marcar` prefixa cada linha com o número dela (`#2575 ...`).

### Menus desenhados em textura

Os itens do menu inicial ("NEW GAME", "CONTINUE", as tarjas "SINGLE
PLAYER"/"ONLINE"...) **não são texto**: o layout
`Ssa_MainMenu_Category_Main.ssq` recorta retângulos de um atlas guardado como
entrada solta do `bin.qpck` (BLZ4 → cabeçalho de 8 bytes → DDS DXT5 com
mipmaps). Os containers `.pres` só listam essas texturas como entradas
"virtuais" (sem dados).

| Entrada do bin.qpck | Textura | Conteúdo |
|---|---|---|
| 18575 | `Title_Menu_Text` | menu principal |
| 20593 | `Options_Menu_Text` | menu de opções |

```bash
# Exporta os originais e gera as versões PT-BR (textos em textures_ptbr/gerar_menus.py)
python main.py tex-export "C:\...\bin.qpck" 18575 textures_ptbr/18575_original.png
python main.py tex-export "C:\...\bin.qpck" 20593 textures_ptbr/20593_original.png
python textures_ptbr/gerar_menus.py

# Grava no jogo. O PNG precisa ter o mesmo tamanho do original.
python main.py tex-import "C:\...\bin.qpck" 18575 textures_ptbr/18575_ptbr.png
python main.py tex-import "C:\...\bin.qpck" 20593 textures_ptbr/20593_ptbr.png
python main.py tex-revert "C:\...\bin.qpck" "C:\...\undo_textures.json"
```

O gerador mantém cada item dentro da largura do texto em inglês e da faixa
vertical do original. Se passar disso, o jogo corta o texto (tarja, borda da
tela) ou mostra acentos no recorte do item vizinho.

**Onde estão as outras imagens com texto:** a comparação com o mod chinês
(v1.10.3), que traduziu quase todas as imagens, ficou salva em
`textures_ptbr/texturas_alteradas_mod_chines.tsv` (628 entradas soltas do
`bin.qpck`; as 198 do tipo `dds` já funcionam com `tex-export`/`tex-import`) e
`textures_ptbr/texturas_alteradas_mod_chines_pres.tsv` (texturas dentro dos
containers `.pres`, ainda sem comando de gravação).

## Distribuir a tradução como mod

O mod publicado não contém arquivos do jogo: é a pasta `dados/` (~22 MB, só
traduções revisadas) mais um instalador que aplica tudo na cópia do próprio
jogador, com desinstalação exata.

```bash
# 1. Gera mod_dist/GER-PTBR/dados a partir do banco (lê GER.exe.orig, bin.qpck e data.qpck)
python main.py export-mod "C:\...\GOD EATER RESURRECTION" mod_dist/GER-PTBR --versao 0.1

# 2. Gera "Instalar Traducao PT-BR.exe" + _internal/ (PyInstaller) e copia o LEIA-ME
build_instalador.bat

# 3. Compacte mod_dist/GER-PTBR (exe + _internal + dados + LEIA-ME.txt) e publique
```

O que o instalador (`instalador_ptbr.py`) faz:
- Acha o jogo pela Steam (ou pede o caminho).
- **Antes de gravar qualquer coisa**, confere que o jogo está fechado, que o
  `GER.exe` original tem o SHA-256 esperado e que cada entrada do `.qpck`
  que vai mudar tem o mesmo hash de caminho da versão usada no export.
- Aplica exe, `bin.qpck`, `data.qpck` e texturas com o mesmo código dos
  comandos `exe-apply`, `pres-apply`, `data-apply` e `tex-import`.
- Guarda `ptbr_desinstalar.json` na pasta do jogo. A opção Desinstalar
  devolve os índices e o `GER.exe` exatamente ao estado anterior.
- Cada instalação acrescenta ~1,8 GB ao `bin.qpck`. A opção Compactar
  devolve esse espaço, mas só com a tradução desinstalada, porque compactar
  muda os offsets que a desinstalação usa.

**No seu próprio PC:** seu jogo já está traduzido pelos comandos acima. Se
rodar o instalador nele, "Desinstalar" volta para esse estado, não para o
inglês. Para testar como um jogador, use antes "Verificar integridade dos
arquivos" na Steam.

## Ferramentas para depuração

```bash
python main.py extract tabela.tr2 [saida.json]       # strings de um .tr2 para JSON
python main.py inject traducoes.json tabela.tr2 [saida.tr2]
python main.py validate tabela.tr2
python main.py verify tabela.tr2|pasta              # round trip byte a byte
```

## Formato `.tr2`

Uma tabela com uma ou mais colunas (formato confirmado contra o
[GECV](https://github.com/HaoJun0823/GECV), `TR2Reader.cs`/`TR2Writer.cs`):
cabeçalho de 0x40 bytes, índice de colunas, e por coluna um cabeçalho de 0x80
bytes (nome, tipo como `UTF-8`, `array_size`, número de células), a tabela de
offsets, as strings e um `last_mark` com padding obrigatório até múltiplo de
16. O jogo valida esse alinhamento ao carregar: um `.tr2` desalinhado é
ignorado em silêncio. Detalhes em `tr2_parser.py`/`constants.py` e na seção 1
de `INVESTIGACAO_TEXTO_RUNTIME.md`. Colunas numéricas, ou com vários valores
por célula, são preservadas sem alteração.

## Arquivos

| Arquivo | Função |
|---|---|
| `app.py`, `templates/index.html` | interface web (traduzir, revisar, aplicar bin/data) |
| `main.py` | CLI de todos os comandos acima |
| `db.py` | banco `translations.db` (não versionado) |
| `tr2_parser.py`, `tr2_injector.py`, `constants.py`, `validators.py` | formato `.tr2` |
| `qpck_archive.py`, `blz4.py` | contêiner `.qpck` e compressão BLZ4 |
| `pres_parser.py`, `pres_writer.py`, `pres_archive.py` | contêiner `.pres` do `bin.qpck` |
| `event_scr.py` | duração das legendas das cutscenes (`Event.scr`) |
| `data_archive.py` | tabelas do `data.qpck` |
| `exe_text.py` | texto do `GER.exe` |
| `texture_tool.py`, `textures_ptbr/` | texturas com texto |
| `mt_deepl.py` | tradução automática (DeepL) |
| `mod_export.py`, `instalador_ptbr.py`, `build_instalador.bat`, `LEIA-ME_MOD.txt` | mod distribuível |
| `INVESTIGACAO_TEXTO_RUNTIME.md` | histórico da engenharia reversa |
