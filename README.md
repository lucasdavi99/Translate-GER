# God Eater Resurrection — Ferramenta de Tradução .tr2

Ferramenta CLI em Python para extrair e injetar strings de tradução em arquivos `.tr2` do jogo God Eater Resurrection (PC).

## Requisitos

- Python 3.8+
- Sem dependências externas (apenas stdlib)

## Uso

### 1. Extrair strings para JSON

```bash
python3 main.py extract input.tr2
python3 main.py extract input.tr2 output.json
```

Gera um JSON com todas as strings originais. O campo `translated` fica vazio para você preencher.

### 2. Preencher traduções

Abra o JSON gerado e preencha o campo `"translated"` para cada string:

```json
{
  "id": 1,
  "original": "Elle n'a pas vraiment le sens du rythme...",
  "translated": "Ela não tem muito senso de ritmo...",
  "encoding": "UTF-8",
  "size_original": 79
}
```

Se `"translated"` estiver vazio, a string original é mantida no arquivo final.
Tags HTML como `<br>`, `<b>`, `</b>` devem ser preservadas na tradução.

### 3. Injetar traduções no .tr2

```bash
python3 main.py inject traducoes.json original.tr2
python3 main.py inject traducoes.json original.tr2 saida.tr2
```

O script recalcula **automaticamente** todos os ponteiros, mesmo que as strings traduzidas tenham tamanhos diferentes das originais.

Após a injeção, a validação é executada automaticamente. Para pular:

```bash
python3 main.py inject traducoes.json original.tr2 --no-validate
```

### 4. Validar um arquivo .tr2

```bash
python3 main.py validate arquivo.tr2
```

### 5. Extrair/recompilar um `.qpck`

O jogo não usa arquivos `.tr2` soltos em disco — todo o conteúdo (incluindo
os textos) fica empacotado dentro de containers `.qpck`
(`data.qpck`, `bin.qpck`, `bin_patch.qpck`, `conf.qpck`, na pasta de
instalação do jogo). Para aplicar uma tradução é preciso extrair, traduzir
os `.tr2` extraídos e recompilar o `.qpck`:

```bash
# 1. Extrai todos os arquivos do container (não só os .tr2)
python3 main.py qpck-extract data.qpck data_extraido/

# 2. Extraia/edite/injete as traduções nos .tr2 de data_extraido/
#    (mesmos comandos extract/inject acima, sobrescrevendo os arquivos
#    ali mesmo, com o mesmo nome)

# 3. Recompila um novo .qpck com as traduções aplicadas
python3 main.py qpck-build data_extraido/ data_ptbr.qpck
```

Depois, substitua o `.qpck` original na pasta do jogo pelo novo (com
backup do original). Veja `TUTORIAL.md` para o passo a passo completo.

O formato `.qpck` (container: magic + tabela de offset/hash/tamanho por
arquivo, dados concatenados) foi confirmado a partir do projeto `qpckEater`
(C#), que já fazia extração/recompilação para este jogo.

### 6. Texto do próprio `GER.exe` (menu inicial, opções, dicas) — sem o mod chinês

Parte do texto não está em nenhum `.qpck`: fica compilada dentro do
`GER.exe` (menu inicial, criação de personagem, opções, a linha de ajuda no
rodapé dos menus e falas curtas de combate — ~2600 linhas). Cada linha é um
array estático de 6 ponteiros `[EN, FR, IT, DE, ES, RU]` para strings UTF-8;
são exatamente os endereços que o `GECV_STR.bin` do mod chinês troca em
tempo de execução. Aqui o patch é feito direto no arquivo: o texto PT-BR vai
para uma seção nova (`.ptbr`) e só o ponteiro EN de cada linha traduzida é
redirecionado — sem limite de tamanho por linha e sem DLL.

```bash
# 1. Importa as linhas para o banco (aba "GER.exe" da interface web)
python3 main.py exe-import "C:\...\GOD EATER RESURRECTION\GER.exe"

# 2. Traduza e marque como revisado na interface web. Depois, com o jogo FECHADO:
python3 main.py exe-apply "C:\...\GOD EATER RESURRECTION\GER.exe"

# Desfazer (restaura o GER.exe.orig criado no primeiro exe-apply)
python3 main.py exe-revert "C:\...\GOD EATER RESURRECTION\GER.exe"
```

O jogo deve estar configurado em **inglês**. Marcadores como `%d`/`%s`
precisam ser mantidos — linhas que os perdem são rejeitadas no apply. Se a
Steam "verificar arquivos" ou atualizar o jogo, o `GER.exe` volta ao
original: basta rodar `exe-apply` de novo.

### 7. Menus desenhados em textura (menu inicial, menu de opções)

Os itens do menu inicial ("NEW GAME", "CONTINUE", "OPTIONS", "EXIT GAME",
"MAIN MENU" e as tarjas "SINGLE PLAYER"/"ONLINE") **não são texto**: são
recortes de uma imagem. O layout `Ssa_MainMenu_Category_Main.ssq` recorta
retângulos de um atlas 1024x768, guardado como entrada solta do `bin.qpck`
(BLZ4 → cabeçalho de 8 bytes → DDS DXT5 com mipmaps). Os containers `.pres`
só listam essas texturas como entradas "virtuais" (sem dados).

| Entrada do bin.qpck | Textura | Conteúdo |
|---|---|---|
| 18575 | `Title_Menu_Text` | menu principal |
| 20593 | `Options_Menu_Text` | menu de opções |

```bash
# Exporta os originais e gera as versões PT-BR (textos em textures_ptbr/gerar_menus.py)
python3 main.py tex-export "C:\...\bin.qpck" 18575 textures_ptbr/18575_original.png
python3 main.py tex-export "C:\...\bin.qpck" 20593 textures_ptbr/20593_original.png
python3 textures_ptbr/gerar_menus.py

# Grava no jogo (jogo fechado). O PNG precisa ter o mesmo tamanho do original.
python3 main.py tex-import "C:\...\bin.qpck" 18575 textures_ptbr/18575_ptbr.png
python3 main.py tex-import "C:\...\bin.qpck" 20593 textures_ptbr/20593_ptbr.png

# Desfazer (undo_textures.json fica ao lado do bin.qpck)
python3 main.py tex-revert "C:\...\bin.qpck" "C:\...\undo_textures.json"
```

**Onde estão as outras imagens com texto.** Para achar o menu, o `bin.qpck` do
mod chinês (v1.10.3) foi comparado com o original. Como ele traduziu
praticamente todas as imagens, as diferenças mostram onde há texto desenhado.
O resultado ficou salvo no projeto, então o mod não é mais necessário:

- `textures_ptbr/texturas_alteradas_mod_chines.tsv`: 628 entradas soltas do
  `bin.qpck`. As 198 do tipo `dds` já funcionam com `tex-export`/`tex-import`.
- `textures_ptbr/texturas_alteradas_mod_chines_pres.tsv`: texturas dentro
  dos containers `.pres` (ex.: "CHARACTER ENTRY"). Ainda não há comando para
  gravá-las, porque dependem do `replace_payload` do `.pres`.

## Distribuir a tradução como mod

O mod publicado não contém arquivos do jogo: é a pasta `dados/` (~22 MB,
só traduções revisadas) mais um instalador que aplica tudo na cópia do
próprio jogador, com desinstalação exata.

```bash
# 1. Gera mod_dist/GER-PTBR/dados a partir do banco (lê GER.exe.orig, bin.qpck e data.qpck)
python3 main.py export-mod "C:\...\GOD EATER RESURRECTION" mod_dist/GER-PTBR --versao 0.1

# 2. Gera "Instalar Traducao PT-BR.exe" (PyInstaller) e copia o LEIA-ME
build_instalador.bat

# 3. Compacte mod_dist/GER-PTBR (exe + dados + LEIA-ME.txt) e publique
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

**No seu próprio PC:** seu jogo já está traduzido pelos comandos de
desenvolvimento. Se rodar o instalador nele, "Desinstalar" volta para esse
estado, não para o inglês. Para testar como um jogador, use antes
"Verificar integridade dos arquivos" na Steam.

## O que ainda depende do mod chinês

O projeto não depende mais do mod para traduzir. Só duas funções antigas o
usam, e ficaram sem uso desde que o texto do exe passou a ser aplicado direto
no `GER.exe` (`exe-apply`):

- `package`: monta a pasta do mod em cima do `dinput8.dll` e das DLLs do
  `CE_DATA` do mod chinês.
- Importação de `GECV_STR.bin`/`GECV_TITLE.bin` (botão na interface,
  `gecv-extract`, `harvest-gecv-originals`).

## Estrutura do Arquivo .tr2

```
0x00–0x07   Magic ".tr2" + campos de versão
0x08–0x3F   Nome/Label do arquivo (56 bytes, null-padded)
0x44        Offset absoluto do início do data block
0x4C/0x50   Tamanho total do data block (dois campos espelho)
0x54        STRING_COUNT (número de strings)
0xB0        Encoding (string null-terminated, max 16 bytes)
0xE0+       Bloco de controle; o DWORD igual a STRING_COUNT é seguido
            imediatamente pela pointer table
POINTER TABLE  (STRING_COUNT + 1) DWORDs little-endian, offsets relativos
               ao início do data block
STRINGS     Strings null-terminated sequencialmente
```

**Nota:** O data block começa antes da pointer table. A localização exata da
pointer table é descoberta dinamicamente — não é um offset fixo.

## Estrutura de Arquivos

```
god_eater_translator/
├── main.py          # CLI (extract / inject / validate)
├── tr2_parser.py    # Leitura e extração de .tr2
├── tr2_injector.py  # Injeção com recálculo de ponteiros
├── validators.py    # Validação estrutural
├── constants.py     # Offsets e constantes do formato
└── README.md
```

## Exemplo Completo

```bash
# 1. Extrair
python3 main.py extract 00000002_0001EB4FF23DBE41.tr2

# 2. Editar 00000002_0001EB4FF23DBE41.json (preencher "translated")

# 3. Injetar
python3 main.py inject 00000002_0001EB4FF23DBE41.json \
               00000002_0001EB4FF23DBE41.tr2 \
               00000002_0001EB4FF23DBE41_ptbr.tr2

# 4. Validar
python3 main.py validate 00000002_0001EB4FF23DBE41_ptbr.tr2
```

## Teste de Integridade (Round-trip)

Para verificar que a ferramenta está correta, injete o JSON **sem traduções** (campo `translated` vazio). O arquivo gerado deve ser **byte-a-byte idêntico** ao original:

```bash
python3 main.py extract original.tr2 test.json
python3 main.py inject test.json original.tr2 roundtrip.tr2
cmp original.tr2 roundtrip.tr2  # sem saída = idênticos
```

## Tipos de Arquivo

Alguns arquivos `.tr2` contêm dados estruturais (nomes de objetos, configuração)
em vez de diálogo traduzível. Nesses casos, `validate` e `extract` reportam
que o arquivo não é traduzível. Exemplos identificados:

- `base_obj_name` — nomes de objetos base
- `en_trig_group` — dados de trigger de inimigos
- `en_base` — dados base de inimigos
