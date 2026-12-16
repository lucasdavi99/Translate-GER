# God Eater Resurrection / God Eater 2 Rage Burst — Tradução PT-BR

Ferramentas para traduzir God Eater Resurrection (GER) e God Eater 2 Rage
Burst (GE2RB), versões PC/Steam, para português: extração do texto do jogo
para um banco SQLite, interface web para traduzir e revisar, gravação de
volta nos arquivos do jogo e geração de um mod que outros jogadores instalam
na própria cópia.

> **Estado do projeto (dezembro de 2026):** encerrado. Os dois jogos têm mod
> gerado por estas ferramentas; o do GE2RB é versão de teste, sem revisão linha
> a linha. Nenhuma funcionalidade nova está planejada; este README e os
> comentários dos módulos são o registro de como tudo funciona.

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
| `bin.qpck` → `.pres` → `String_str` | legendas de voz em missão e tutorial (~11 mil falas no GER) | `pstr-*`; arquivos `pstr` do banco |
| `data.qpck` (`.tr2` direto) | itens/armas (showpiece), enciclopédia NORN, no GE2RB também falas de rádio, melhorias de arma (`karma`) e legendas de voz (`src_voiceevent_text`) | aba **data.qpck**; `data-*` |
| `GER.exe` | menus do PC, opções, ajudas de rodapé, falas curtas de combate | aba **GER.exe**; `exe-*` |
| texturas do `bin.qpck` | menu inicial e menu de opções (texto desenhado) | `textures_ptbr/`; `tex-*` |

## Outros jogos (GE2 Rage Burst)

Cada jogo tem seu perfil (`game_profile.py`) e seu próprio banco
(`translations.db` para o GER, `translations_ge2rb.db` para o GE2RB). Escolha com
`python main.py --jogo ge2rb <comando>` ou com a variável `TRANSLATE_GAME=ge2rb`
(vale também para `python app.py`). Os comandos são os mesmos abaixo, trocando
`GER.exe` por `GE2RB.exe` e usando pastas de trabalho separadas (`ge2rb/`).

O que muda no GE2RB:

- Os `.kst` `mission` e `names` são entradas avulsas do `bin.qpck`; o
  `names.kst` tem campos numéricos que o parser confunde com ponteiros. Eles
  ficam listados em `ge2rb/kst_en/ponteiros_falsos.json` e o `kst-apply` não
  mexe neles (sem isso, o save novo ficava sem arma).
- O texto das legendas de voz está na tabela `src_voiceevent_text` do
  `data.qpck`; os `.pres` só guardam o id. Veja `falas_voz.py`.
- As texturas do menu ficam dentro dos `.pres` (`pres_textures.py`,
  `textures_ge2rb/gerar_texturas.py`, comando `pres-tex-export`), e o menu
  principal é uma textura avulsa do `bin.qpck`.
- `reuse` copia do banco do GER as traduções de textos em inglês idênticos
  (`python main.py --jogo ge2rb reuse translations.db`).
- A tradução foi feita em lotes com `traduzir_lote.py` (ver abaixo), seguindo
  o glossário de `ge2rb/guia_estilo.md`. O banco não é versionado: o registro
  das traduções está em `ge2rb/traducao/*.json` (`traduzir_lote.py restore`
  recria o banco a partir deles).

## Fluxo de trabalho

```bash
# 1. Extrair para pastas de trabalho e importar no banco (uma vez)
python main.py pres-extract "C:\...\bin.qpck" "C:\...\Arquivos Extraidos"
python main.py pres-import "C:\...\Arquivos Extraidos"
python main.py data-extract "C:\...\data.qpck" data_en
python main.py data-import data_en
python main.py kst-extract "C:\...\bin.qpck" kst_en
python main.py kst-limits "C:\...\bin.qpck" kst_en     # limites de tamanho por string (limites.json)
python main.py kst-import kst_en
python main.py pstr-extract "C:\...\bin.qpck" pstr_en  # legendas de voz
python main.py pstr-import pstr_en
python main.py exe-import "C:\...\GER.exe"

# 2. Traduzir e marcar como revisado na interface web
#    (opcional: python main.py mt-run para tradução automática pendente de revisão)

# 3. Gravar no jogo (jogo FECHADO). Na interface: "🚀 Aplicar no jogo" (bin/data).
python main.py pres-apply "C:\...\bin.qpck" "C:\...\Arquivos Extraidos"
python main.py kst-apply "C:\...\bin.qpck" kst_en
python main.py data-apply "C:\...\data.qpck" data_en
python main.py exe-apply "C:\...\GER.exe"
```

Só arquivos **revisados** são gravados (`--sem-revisao` ignora isso no
`data-apply`/`exe-apply`). Cada apply só acrescenta dados ao fim do `.qpck` e
guarda um arquivo de undo:

```bash
python main.py pres-revert "C:\...\bin.qpck" "C:\...\Arquivos Extraidos\undo_bin.json"
python main.py kst-revert "C:\...\bin.qpck" kst_en/undo_kst.json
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
# 0. (GE2RB) confira o banco contra os problemas já vistos em jogo
python auditar_traducao.py

# 1. Gera mod_dist/GER-PTBR/dados a partir do banco (lê GER.exe.orig, bin.qpck e data.qpck)
python main.py export-mod "C:\...\GOD EATER RESURRECTION" mod_dist/GER-PTBR --versao 0.1
#    GE2RB: python main.py --jogo ge2rb export-mod "C:\...\GOD EATER 2 Rage Burst" mod_dist/GE2RB-PTBR --versao 0.3

# 2. Gera "Instalar Traducao PT-BR.exe" + DLLs (Nuitka, formato de pasta) e copia o LEIA-ME
build_instalador.bat          # GER
build_instalador.bat ge2rb    # GE2RB

# 3. Compacte mod_dist/GER-PTBR (exe + DLLs + dados + LEIA-ME.txt) e publique
```

O `build_instalador.bat` exige o Visual Studio (MSVC) e um `.venv` na raiz. Ele
usa Nuitka porque o executável do PyInstaller gerava falso positivo em
antivírus (Windows Defender e Nexus Mods). Ainda assim, o instalador não é
assinado, e um antivírus pode reclamar.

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

## Armadilhas já encontradas

Cada uma já causou um defeito real em jogo; as correções estão no código.

- **Nomes longos em `.kst` derrubam o jogo.** O jogo copia cada string para um
  buffer fixo e dá `assert` se passar dele; abrir um save com nome de item
  acima de 32 bytes fechava o jogo. `kst-limits` calcula o teto de cada slot
  comparando com os outros idiomas, e `kst_archive` recusa o que passa disso.
- **O jogo lê os `.kst` das entradas avulsas** do `bin.qpck`, não das cópias
  dentro dos `.pres`. Gravar só nos `.pres` não muda nada na tela.
- **Valores numéricos que parecem ponteiros.** No `names.kst` do GE2RB, 33
  campos coincidiam com o início de uma string e eram reescritos, o que
  corrompia os itens iniciais. Ver `ponteiros_falsos.json`.
- **Seção vazia no exe.** `exe-apply` sem nenhuma tradução criava uma seção de
  tamanho 0 e o Windows recusava abrir o `.exe`; agora o exe fica intacto.
- **Legendas de cena somem cedo.** O tempo vem do `Event.scr`; o texto em PT-BR
  é maior que o inglês, então `traduzir_lote.py duracoes` estende cada legenda
  (até a próxima, com teto de 2,5 s além do tempo do estúdio).
- **`.tr2` desalinhado** é ignorado em silêncio (ver o formato abaixo).
- **Rodar `*-extract` com o mod instalado** lê o texto já em português. Extraia
  de uma cópia limpa do jogo (ou desinstale antes).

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
| `kst_parser.py`, `kst_archive.py`, `kst_limits.py` | tabelas `.kst` (missões, itens, habilidades) e limites de tamanho por string |
| `pstr_archive.py` | legendas de voz em missão (`String_str`) |
| `exe_text.py` | texto do `GER.exe`/`GE2RB.exe` |
| `texture_tool.py`, `pres_textures.py`, `textures_ptbr/`, `textures_ge2rb/` | texturas com texto |
| `game_profile.py` | o que muda de um jogo para o outro (GER, GE2RB) |
| `mt_deepl.py` | tradução automática (DeepL) |
| `traduzir_lote.py`, `falas_voz.py`, `reuse.py`, `auditar_traducao.py`, `ge2rb/guia_estilo.md` | tradução em lotes do GE2RB, reuso de traduções do GER e conferência antes de gerar o mod |
| `mod_export.py`, `instalador_ptbr.py`, `build_instalador.bat`, `LEIA-ME_MOD.txt`, `LEIA-ME_MOD_GE2RB.txt` | mod distribuível |
| `assets/` | ícone do instalador (`gerar_icone.py` recria a partir de `logo_original.png`) |
| `INVESTIGACAO_TEXTO_RUNTIME.md` | histórico da engenharia reversa |
