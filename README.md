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
