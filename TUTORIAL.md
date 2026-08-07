# Tutorial Completo — God Eater Resurrection Tradutor

Um guia prático e detalhado para traduzir o jogo **God Eater Resurrection** do francês para português brasileiro (ou qualquer outro idioma), sem a necessidade de conhecimento técnico avançado.

---

## 📑 Índice

1. [Visão Geral do Projeto](#visão-geral-do-projeto)
2. [Termos Técnicos Explicados](#termos-técnicos-explicados)
3. [Estrutura de Pastas do Projeto](#estrutura-de-pastas-do-projeto)
4. [Requisitos e Instalação](#requisitos-e-instalação)
5. [Como Funciona a Engenharia Reversa do .tr2](#como-funciona-a-engenharia-reversa-do-tr2)
6. [Guia Prático: Interface Web](#guia-prático-interface-web)
7. [Guia Prático: Linha de Comando (CLI)](#guia-prático-linha-de-comando-cli)
8. [Instalando a Tradução no Jogo](#instalando-a-tradução-no-jogo)
9. [Boas Práticas e Dicas de Segurança](#boas-práticas-e-dicas-de-segurança)
10. [Solução de Problemas](#solução-de-problemas)
11. [Perguntas Frequentes](#perguntas-frequentes)

---

## 🎮 Visão Geral do Projeto

### O Objetivo

O jogo **God Eater Resurrection** foi originalmente lançado em francês e em outras línguas, mas nunca recebeu uma tradução oficial para português brasileiro. Este projeto oferece uma ferramenta para traduzir os textos do jogo (diálogos, menus, descrições) do francês para português de forma segura e confiável.

### O que o Projeto Faz

A ferramenta permite que qualquer pessoa:

1. **Extraia** os textos do jogo diretamente dos arquivos `tr2` (formato proprietário do jogo)
2. **Traduza** os textos para português (ou qualquer idioma)
3. **Recompile** os textos modificados de volta para o formato original
4. **Substitua** os arquivos originais do jogo com as versões traduzidas

Tudo isso **sem danificar ou corromper** o jogo, pois a ferramenta usa engenharia reversa para entender exatamente como o jogo armazena esses dados.

### Como Funciona na Prática

O fluxo é bem simples:

```
Arquivo .tr2 original do jogo
         ↓
    EXTRAIR (converte em JSON legível)
         ↓
    JSON com todos os textos
         ↓
    TRADUZIR (você preenche as colunas)
         ↓
    JSON com textos traduzidos
         ↓
    INJETAR (converte de volta para .tr2)
         ↓
Arquivo .tr2 traduzido
         ↓
    COPIAR para a pasta do jogo
         ↓
🎮 Jogo em português!
```

---

## 📚 Termos Técnicos Explicados

Se você não tem experiência com programação, vamos esclarecer alguns termos que você verá neste guia:

### String
Uma "string" é simplesmente um **pedaço de texto**. No contexto deste projeto, é cada frase, diálogo ou mensagem que aparece no jogo.

**Exemplo:**
```
"Elle n'a pas vraiment le sens du rythme..." → "Ela não tem muito senso de ritmo..."
```

### Encoding
É a **forma como o computador armazena texto**. O jogo usa principalmente UTF-8, que é um padrão universal que funciona com qualquer idioma.

Você não precisa se preocupar com isso — a ferramenta cuida automaticamente.

### Arquivo .tr2
É um arquivo **compactado** que contém todos os textos do jogo. Não é um arquivo normal como `.txt`, mas um formato especial criado pela desenvolvedora do jogo.

Pense nele como uma caixa fechada com todos os diálogos do jogo dentro.

### Engenharia Reversa
É o processo de **estudar como algo funciona** sem ter acesso ao código-fonte ou documentação.

Neste caso, análise de um arquivo `.tr2` original para entender sua estrutura interna, permitindo modificá-lo com segurança.

### JSON
É um **formato de dados legível para humanos**. Pareça com um documento estruturado que contém informações organizadas.

**Exemplo:**
```json
{
  "id": 1,
  "original": "Elle n'a pas vraiment le sens du rythme...",
  "translated": "Ela não tem muito senso de ritmo..."
}
```

### CLI (Command Line Interface)
É uma forma de usar o computador **digitando comandos em vez de clicar em botões**. Para alguns, pode ser mais rápido; para outros, a interface web é mais amigável.

### Ponteiros (Pointers)
São **endereços** que o jogo usa para saber onde encontrar cada texto dentro do arquivo. Quando você muda o tamanho de um texto, o jogo precisa atualizar esses endereços.

A boa notícia: **a ferramenta recalcula isso automaticamente para você**.

---

## 📂 Estrutura de Pastas do Projeto

```
Translate-GDR/                          ← Pasta principal do projeto
├── main.py                             ← Arquivo principal (CLI)
├── app.py                              ← Servidor da interface web
├── start.sh                            ← Script para iniciar tudo facilmente
├── tr2_parser.py                       ← Código para ler arquivos .tr2
├── tr2_injector.py                     ← Código para modificar arquivos .tr2
├── validators.py                       ← Código para verificar integridade
├── constants.py                        ← Valores fixos usados no projeto
├── README.md                           ← Documentação técnica
├── TUTORIAL.md                         ← Este arquivo!
├── arquivos-tr2/                       ← Pasta onde você coloca os arquivos do jogo
│   ├── 00000002_0001EB4FF23DBE41.tr2
│   ├── 00000003_00025A84A5B46946.tr2
│   └── ... (outros arquivos)
├── database.db                         ← Banco de dados (criado automaticamente)
└── traducoes/                          ← Pasta onde ficam os JSONs com traduções
    ├── 00000002_0001EB4FF23DBE41.json
    ├── 00000003_00025A84A5B46946.json
    └── ... (outros JSONs)
```

**O que você precisa saber:**
- Coloque seus arquivos `.tr2` dentro de `arquivos-tr2/`
- Não modifique nenhum arquivo `.py` (código) se não souber o que está fazendo
- Os JSONs com suas traduções ficam em `traducoes/`
- O `database.db` é criado automaticamente — não delete

---

## ⚙️ Requisitos e Instalação

### Requisitos do Sistema

#### Windows
- Windows 7 ou superior
- Acesso a um terminal (Command Prompt ou PowerShell)

#### macOS
- macOS 10.12 (Sierra) ou superior
- Terminal (já vem incluído)

#### Linux
- Qualquer distribuição moderna
- Terminal/Console

### Requisitos de Software

Você precisa ter **Python 3.8 ou superior** instalado. Python é uma linguagem de programação que permite rodar este projeto.

#### Como Verificar se Você Tem Python Instalado

1. Abra seu terminal (Command Prompt no Windows, Terminal no Mac/Linux)
2. Digite:
   ```bash
   python3 --version
   ```
3. Se aparecer algo como `Python 3.10.0`, você está pronto!
4. Se aparecer "comando não encontrado", você precisa instalar Python

#### Como Instalar Python

**Windows:**
1. Acesse https://www.python.org/downloads/
2. Clique em "Download Python 3.x.x"
3. Execute o instalador
4. **IMPORTANTE**: Marque a opção "Add Python to PATH"
5. Clique "Install Now"

**macOS:**
1. Você provavelmente já tem Python 2 instalado, mas precisa do Python 3
2. Instale via Homebrew: `brew install python3`
3. Ou baixe em https://www.python.org/downloads/

**Linux:**
```bash
# Ubuntu/Debian
sudo apt-get install python3 python3-pip

# Fedora/RHEL
sudo dnf install python3 python3-pip
```

### Dependências do Projeto

O projeto precisa de duas dependências extras: Flask (para a interface web) e langdetect
(para o filtro opcional de "importar somente inglês").

```bash
pip3 install -r requirements.txt
```

Ou se você preferir usar o comando `pip` (sem o `3`):

```bash
pip install -r requirements.txt
```

Se preferir instalar manualmente: `pip install flask langdetect`.

---

## 🔍 Como Funciona a Engenharia Reversa do .tr2

Entender como a engenharia reversa funciona ajuda a confiar no processo. Não se preocupe — é bem mais simples do que parece!

### A Estrutura Interna de um Arquivo .tr2

O arquivo `.tr2` é como um **arquivo compactado** (como `.zip`), mas com um formato especial criado pelo jogo. Ele contém:

#### 1️⃣ Cabeçalho (Header)
É o início do arquivo com informações gerais:

```
Bytes 0x00-0x07:  Magic ".tr2" + versão
Bytes 0x08-0x3F:  Nome/Label (ex: "script_name")
Bytes 0x44:       Onde começam os dados reais
Bytes 0x4C-0x50:  Tamanho total dos dados
Bytes 0x54:       Quantas strings estão no arquivo
Bytes 0xB0:       Em qual idioma/encoding está
```

**O quê você precisa entender:**
- Esses dados **não devem ser alterados** (exceto os textos)
- A ferramenta preserva tudo isso automaticamente

#### 2️⃣ Pointer Table (Tabela de Apontadores)
É como um **índice de um livro**. Ele diz ao jogo: "a string número 1 começa no byte 500, a string número 2 começa no byte 750", etc.

```
String 0 → começa no byte 512
String 1 → começa no byte 600
String 2 → começa no byte 750
String 3 → começa no byte 920
...
```

**O quê você precisa entender:**
- Quando você muda um texto, ele pode ficar maior ou menor
- A ferramenta **recalcula esse índice automaticamente**
- Por isso é seguro traduzir — o jogo sempre encontrará os textos

#### 3️⃣ Data Block (Bloco de Dados)
É onde os **textos reais estão armazenados**, um após o outro.

```
String 0: "Bonjour" + \0
String 1: "Au revoir" + \0
String 2: "Merci beaucoup" + \0
...
```

O `\0` é um "terminador" — ele marca o fim de cada texto.

### Como a Ferramenta Trabalha

#### ✅ Extrair (Extract)

1. Lê o cabeçalho e descobre a estrutura
2. Lê a pointer table e descobre onde cada texto começa
3. Extrai cada string e a converte em JSON legível
4. Preserva informações como encoding original e tamanho

```python
# O que acontece internamente (simplificado)
for i in range(quantidade_de_strings):
    posição_início = pointer_table[i]
    posição_fim = pointer_table[i + 1]
    texto = dados[posição_início:posição_fim]
    
    arquivo_json.adicionar({
        "id": i,
        "original": texto,
        "translated": "",  # Você preencherá isso
        "encoding": "UTF-8"
    })
```

#### ✏️ Traduzir

Você abre o arquivo JSON e preenche manualmente:

```json
{
  "id": 0,
  "original": "Elle n'a pas vraiment le sens du rythme...",
  "translated": "Ela não tem muito senso de ritmo...",
  "encoding": "UTF-8",
  "size_original": 79
}
```

#### 🔄 Injetar (Inject)

1. Lê o JSON com suas traduções
2. **Recalcula** os novos tamanhos
3. **Reconstrói** a pointer table
4. **Monta** um novo arquivo .tr2 com:
   - Cabeçalho original (intacto)
   - Nova pointer table (recalculada)
   - Novos textos (seus)

```python
# Simplificado
novo_pointer_table = []
offset_atual = 0

for string in traducoes:
    novo_pointer_table.append(offset_atual)
    texto_novo = string["translated"]
    offset_atual += len(texto_novo) + 1  # +1 para o \0
```

#### ✔️ Validar (Validate)

A ferramenta verifica se o arquivo .tr2 está correto:

- O cabeçalho é válido?
- A pointer table está correta?
- Todas as strings podem ser lidas?
- O arquivo é decifrável pelo jogo?

Se tudo passar, você pode confiar que o jogo carregará o arquivo.

### O Teste de Integridade (Round-Trip Test)

Para garantir que a ferramenta não danifica nada:

1. Você extrai um arquivo original
2. Reinjeta **sem fazer nenhuma mudança** (campo "translated" vazio)
3. Compara o arquivo resultado com o original

Se forem **100% idênticos byte-a-byte**, significa que a ferramenta é segura!

---

## 🖥️ Guia Prático: Interface Web

Se você prefere uma interface gráfica em vez de digitar comandos, a interface web é para você.

### Iniciando a Interface Web

#### Opção 1: Usando o Script de Inicialização (Recomendado)

```bash
./start.sh
```

#### Opção 2: Diretamente com Python

Abra seu terminal na pasta do projeto e digite:

```bash
python3 app.py
```

**O que aparecerá:**
```
 * Running on http://127.0.0.1:5000
 * Press CTRL+C to quit
```

### Acessando a Interface

1. Abra seu navegador (Chrome, Firefox, Safari, Edge, etc)
2. Acesse: **http://localhost:5000**
3. Você verá uma interface com:
   - Uma **barra lateral esquerda** com lista de arquivos
   - Uma **área central** para editar traduções
   - **Botões** no topo para importar/exportar

### Passo 1: Importando Arquivos

Antes de traduzir, você precisa importar os arquivos `.tr2` do jogo.

#### Como Encontrar os Arquivos do Jogo

**Windows:**
```
C:\Program Files (x86)\Steam\steamapps\common\God Eater Resurrection\data\text
```

ou se você tem em outro local:

```
C:\sua-pasta-personalizada\God Eater Resurrection\data\text
```

**macOS:**
```
~/Library/Application Support/Steam/steamapps/common/God Eater Resurrection/data/text
```

**Linux:**
```
~/.steam/steamapps/common/God Eater Resurrection/data/text
```

#### Importando

1. Na interface web, clique em **"Importar"** (botão no topo esquerdo)
2. Uma janela aparecerá pedindo o **caminho completo** da pasta
3. Cole o caminho. **Exemplo:**
   ```
   C:\Program Files (x86)\Steam\steamapps\common\God Eater Resurrection\data\text
   ```
4. Clique em **"Iniciar Importação"**
5. Acompanhe a barra de progresso
6. Quando terminar, você verá a lista de arquivos na lateral esquerda

> **Nota:** A importação em segundo plano significa que você pode fechar a janela e continuar usando a ferramenta enquanto ela termina. Cada arquivo `.tr2` leva alguns segundos para ser processado.

### Passo 2: Traduzindo Strings

#### Selecionando um Arquivo

Na barra lateral esquerda, você verá uma lista de arquivos como:

```
📄 00000002_0001EB4FF23DBE41 [████░░░░░░] 40%
📄 00000003_00025A84A5B46946 [██████░░░] 60%
📄 00000006_000D07EF74C14804 [░░░░░░░░░░] 0%
```

Clique em qualquer arquivo para abri-lo no editor.

#### Entendendo os Indicadores

- **Barra colorida**: Mostra quantas strings você já traduziu (porcentagem)
  - Verde (DONE): Todas as strings traduzidas ✓
  - Amarelo (parcial): Tradução em andamento
  - Cinza: Nenhuma string traduzida

- **Anel circular no cabeçalho**: Mostra o progresso **total de todos** os arquivos

#### Filtrando Arquivos

Use a **caixa de busca** no topo da barra lateral para:

- Buscar por **nome do arquivo**: `00000002`
- Buscar por **conteúdo**: Digite uma palavra que aparece no jogo

Clique em **"Não traduzidos"** para mostrar apenas arquivos que ainda têm strings pendentes.

#### O Editor de Traduções

Quando você clica em um arquivo, aparece uma tabela assim:

```
┌─────┬──────────────────────────────┬──────────────────────────────┐
│ #   │ Original (Francês)           │ Tradução (Português)         │
├─────┼──────────────────────────────┼──────────────────────────────┤
│ 0   │ Elle n'a pas vraiment...     │ [campo vazio para digitação] │
│ 1   │ Merci beaucoup!              │ [campo vazio para digitação] │
│ 2   │ Au revoir                    │ [campo vazio para digitação] │
│ 3   │ <br>Texte avec balises<br>  │ [campo vazio para digitação] │
└─────┴──────────────────────────────┴──────────────────────────────┘
```

**Como usar:**

1. Clique no campo de tradução (coluna da direita)
2. Digite a tradução correspondente em português
3. Pressione `Tab` para ir para a próxima string (ou use o mouse)

**Sobre as Tags HTML:**

Se você vir algo como `<br>`, `<b>`, `</b>` no texto original:

```
Original: "Olá!<br>Tudo bem?"
```

Você **deve** manter essas tags no mesmo lugar:

```
Tradução: "Oi!<br>Tudo bem com você?"
```

Essas tags controlam como o texto aparece no jogo (quebras de linha, negrito, etc).

#### Strings Vazias

Se você vir uma string com fundo cinza escuro e vazia no original:

```
0   │ [fundo cinza - vazio] │ [campo desabilitado]
```

Isso significa que aquele texto não existe no jogo. Você **não precisa** traduzi-lo — ele não conta para o progresso.

#### Salvamento Automático

**Ótima notícia:** Você não precisa clicar em nenhum botão de salvar!

- As traduções são salvas **automaticamente** 600 milissegundos após você parar de digitar
- Você pode sair da página e suas traduções serão preservadas
- Se o servidor cair, a última tradução salva no servidor é mantida

#### Navegação por Teclado (Atalhos)

| Tecla | O que faz |
|-------|-----------|
| `Tab` | Vai para a próxima string |
| `Shift+Tab` | Volta para a string anterior |
| `Ctrl+S` / `Cmd+S` | Não necessário (auto-save), mas não causa erros |

### Passo 3: Exportando Arquivos

#### Opção A: Exportar um Arquivo Individual

1. Selecione o arquivo na barra lateral
2. No topo da área de edição, clique em **"Exportar"**
3. O arquivo será baixado com o nome: `00000002_0001EB4FF23DBE41_ptbr.tr2`

> O sufixo `_ptbr` significa "português brasil". Você pode renomear depois se quiser.

#### Opção B: Exportar Todos os Arquivos em Lote

1. Clique em **"Exportar Tudo"** na barra lateral
2. Digite o **caminho de destino** onde quer salvar os arquivos traduzidos
   - Exemplo: `C:\Meus Documentos\GER-Traduzido`
3. Clique em **"Iniciar Exportação"**
4. Acompanhe a barra de progresso
5. Quando terminar, todos os arquivos `.tr2` traduzidos estarão na pasta informada

---

## 💻 Guia Prático: Linha de Comando (CLI)

Se você prefere digitar comandos em vez de usar a interface web, siga este guia. Não é mais complicado — só é diferente!

### Conceitos Básicos do Terminal

Se você nunca usou terminal antes, saiba que:

- Você digita um **comando** e pressiona **Enter** para executá-lo
- O computador responde com uma mensagem ou realiza a ação
- Você usa `cd` para navegar entre pastas

```bash
# Abrir terminal na pasta do projeto
cd /caminho/para/Translate-GDR

# Ou no Windows:
cd C:\Users\SeuUsuario\Desktop\Translate-GDR
```

### Comando 1: Extrair Strings

Este comando **lê um arquivo .tr2 e cria um JSON** que você pode editar.

```bash
python3 main.py extract arquivo_entrada.tr2
```

**Ou especificando o nome do arquivo de saída:**

```bash
python3 main.py extract arquivo_entrada.tr2 arquivo_saida.json
```

**Exemplo prático:**

```bash
# Extrai o arquivo e salva como "traducoes.json"
python3 main.py extract arquivos-tr2/00000002_0001EB4FF23DBE41.tr2 traducoes.json
```

**O que será criado:**

Um arquivo `traducoes.json` parecido com isto:

```json
[
  {
    "id": 0,
    "original": "Elle n'a pas vraiment le sens du rythme...",
    "translated": "",
    "encoding": "UTF-8",
    "size_original": 79
  },
  {
    "id": 1,
    "original": "Merci beaucoup!",
    "translated": "",
    "encoding": "UTF-8",
    "size_original": 15
  }
]
```

### Passo 2: Editar o JSON com Suas Traduções

1. Abra o arquivo `.json` com um **editor de texto**:
   - Windows: Bloco de Notas, VS Code, Notepad++
   - Mac: TextEdit, VS Code
   - Linux: gedit, nano, VS Code

2. Para cada entrada, preencha o campo `"translated"`:

**Antes:**
```json
{
  "id": 0,
  "original": "Elle n'a pas vraiment le sens du rythme...",
  "translated": "",
  ...
}
```

**Depois:**
```json
{
  "id": 0,
  "original": "Elle n'a pas vraiment le sens du rythme...",
  "translated": "Ela não tem muito senso de ritmo...",
  ...
}
```

**⚠️ Importante:**
- Se você deixar `"translated": ""` vazio, a string original será mantida
- Não adicione nem remova linhas do JSON
- Não altere o campo `"id"` ou `"original"`
- Preserve aspas duplas (`"`) e vírgulas

3. Salve o arquivo com `Ctrl+S` (ou `Cmd+S` no Mac)

### Passo 3: Injetar (Recompilar) o Arquivo .tr2

Agora você tem um JSON com traduções. Precisa convertê-lo de volta para o formato `.tr2`.

```bash
python3 main.py inject arquivo_traducoes.json arquivo_original.tr2
```

**Ou salvando com outro nome:**

```bash
python3 main.py inject arquivo_traducoes.json arquivo_original.tr2 arquivo_saida.tr2
```

**Exemplo prático:**

```bash
# Injeta a tradução e cria um novo arquivo
python3 main.py inject traducoes.json \
                arquivos-tr2/00000002_0001EB4FF23DBE41.tr2 \
                00000002_0001EB4FF23DBE41_ptbr.tr2
```

**O que acontece internamente:**
1. A ferramenta **lê seu JSON** com as traduções
2. **Calcula** o tamanho de cada novo texto
3. **Reconstrói** a pointer table (índice de posições)
4. **Monta** um novo arquivo `.tr2` idêntico ao original, mas com seus textos
5. **Valida** automaticamente para garantir que não há erros

**Se você quiser pular a validação** (não recomendado, mas possível):

```bash
python3 main.py inject traducoes.json arquivo_original.tr2 saida.tr2 --no-validate
```

### Passo 4: Validar um Arquivo .tr2

Antes de usar o arquivo no jogo, você pode verificar se está tudo correto:

```bash
python3 main.py validate seu_arquivo.tr2
```

**Saída se estiver tudo bem:**
```
✓ Arquivo válido e pronto para uso!
```

**Saída se houver problemas:**
```
✗ Erro: Pointer table corrompida
```

Nesse caso, não use o arquivo no jogo.

### Teste de Integridade (Round-Trip Test)

Para **garantir que a ferramenta funciona corretamente** e não vai danificar seus arquivos:

```bash
# 1. Extrai sem traduzir
python3 main.py extract arquivo_original.tr2 teste_integridade.json

# 2. Reinjeta (sem mudanças)
python3 main.py inject teste_integridade.json arquivo_original.tr2 teste_saida.tr2

# 3. Compara os dois arquivos
# No Windows:
fc arquivo_original.tr2 teste_saida.tr2

# No Mac/Linux:
cmp arquivo_original.tr2 teste_saida.tr2
echo $?  # Se mostrar 0, são idênticos!
```

Se os arquivos forem **idênticos byte-a-byte**, significa que a ferramenta é 100% segura!

### Processando Múltiplos Arquivos (Script Automatizado)

Se você quiser traduzir vários arquivos, pode criar um script que faz tudo automaticamente.

**Arquivo `traduzir_tudo.sh` (Mac/Linux):**

```bash
#!/bin/bash

# Esta script extrai, traduz e injeta todos os arquivos .tr2

cd arquivos-tr2/

for arquivo in *.tr2; do
    # Remove a extensão .tr2
    nome="${arquivo%.tr2}"
    
    echo "Processando: $arquivo"
    
    # 1. Extrai
    python3 ../main.py extract "$arquivo" "$nome.json"
    
    # 2. Aqui você editaria manualmente o JSON
    # echo "Edite $nome.json e pressione Enter..."
    # read
    
    # 3. Injeta
    python3 ../main.py inject "$nome.json" "$arquivo" "$nome_ptbr.tr2"
    
    echo "✓ $arquivo concluído!"
done

echo "Todos os arquivos foram processados!"
```

**Arquivo `traduzir_tudo.bat` (Windows):**

```batch
@echo off
cd arquivos-tr2

for %%f in (*.tr2) do (
    set nome=%%~nf
    echo Processando: %%f
    
    REM 1. Extrai
    python3 ..\main.py extract "%%f" "!nome:.tr2=!.json"
    
    REM 3. Injeta
    python3 ..\main.py inject "!nome:.tr2=!.json" "%%f" "!nome:.tr2=!_ptbr.tr2"
    
    echo Completado: %%f
)

echo Todos os arquivos foram processados!
```

---

## 🎮 Instalando a Tradução no Jogo

Uma coisa importante: **o jogo não usa arquivos `.tr2` soltos em disco.**
Não existe uma pasta `data/text` — todo o conteúdo do jogo, incluindo os
textos, fica empacotado dentro de containers `.qpck`
(`data.qpck`, `bin.qpck`, `bin_patch.qpck`, `conf.qpck`). Copiar um `.tr2`
traduzido direto para dentro da pasta do jogo **não tem efeito nenhum** —
o jogo simplesmente não lê esse caminho.

Por isso o fluxo completo é: **extrair o `.qpck` → traduzir os `.tr2`
extraídos → recompilar um novo `.qpck` → substituir o arquivo do jogo.**

### Passo 1: Localizando a Pasta do Jogo

#### Windows
```
C:\Program Files (x86)\Steam\steamapps\common\God Eater Resurrection
```

#### macOS
```
~/Library/Application Support/Steam/steamapps/common/God Eater Resurrection
```

#### Linux
```
~/.steam/steamapps/common/God Eater Resurrection
```

> Se você tem o jogo em um local personalizado, procure pela pasta `God Eater Resurrection`.

Os textos ficam dentro de `data.qpck`, na raiz dessa pasta.

### Passo 2: Fazer um Backup do `.qpck` Original

**IMPORTANTE:** Sempre faça um backup antes de modificar!

Copie `data.qpck` inteiro para um local seguro fora da pasta do jogo antes
de mexer em qualquer coisa:
```
C:\Backup\GER-Original\data.qpck
```

Assim, se algo der errado, você pode restaurar o Steam sem precisar baixar
o jogo de novo (ou usar "Verificar integridade dos arquivos do jogo" no
Steam).

### Passo 3: Extrair o `.qpck`

Pela interface web (botão **"📦 Extrair de .qpck"**) ou pela CLI:

```bash
python3 main.py qpck-extract "C:\...\God Eater Resurrection\data.qpck" data_extraido
```

Isso extrai **todos** os arquivos do container (não só os `.tr2`) — pode
ocupar vários GB, então escolha um destino com espaço livre. Na interface
web, os `.tr2` encontrados já são importados automaticamente para tradução
assim que a extração termina.

### Passo 4: Traduzir

Traduza normalmente pela interface web, ou usando `extract`/`inject` pela
CLI diretamente sobre os arquivos `.tr2` que caíram em `data_extraido/`
(sobrescrevendo-os, com o mesmo nome).

### Passo 5: Recompilar o `.qpck`

Pela interface web (botão **"🛠️ Recompilar .qpck"**) ou pela CLI:

```bash
python3 main.py qpck-build data_extraido data_ptbr.qpck
```

Isso gera um **novo** arquivo `.qpck` — o original em `data_extraido/` (e o
`data.qpck` do jogo) não são alterados nesse passo.

### Passo 6: Substituir o Arquivo do Jogo

1. Com o jogo **fechado**, copie `data_ptbr.qpck` para a pasta do jogo
2. Renomeie para `data.qpck`, substituindo o original (que você já tem em
   backup)
3. Abra o Steam e inicie **God Eater Resurrection**
4. Você deve ver a **tradução em português** em vez do idioma original!

> Se o jogo der erro ao carregar, restaure o `data.qpck` de backup e tente
> novamente (ou use "Verificar integridade dos arquivos do jogo" no Steam).

### Possíveis Problemas e Soluções

#### O jogo não inicia ou dá erro
- O `.qpck` recompilado terminou sem erros (veja a barra de progresso/log)?
- Você renomeou o arquivo corretamente para `data.qpck`?
- Restaure o backup e tente novamente

#### Vejo textos estranhos ou caracteres quebrados
- Possível erro de encoding
- O arquivo `.tr2` pode estar corrompido durante a tradução — rode
  `python3 main.py validate` nele antes de recompilar
- Restaure do backup e tente novamente

#### O jogo inicia, mas o texto continua no idioma original
- O `.tr2` traduzido estava mesmo dentro da pasta `data_extraido/` usada
  no `qpck-build`, com o mesmo nome do arquivo extraído?
- Você recompilou depois de salvar as traduções (a recompilação lê o
  banco de dados no momento em que você clica em "Recompilar")?
- Você substituiu o `data.qpck` correto (o do jogo, não uma cópia)?

---

## 🛡️ Boas Práticas e Dicas de Segurança

### Protegendo Seus Arquivos

#### 1. Sempre Faça Backups
```
Original (Backup seguro)
    ↓
Cópia de trabalho
    ↓
Traduzir e testar
    ↓
Se funcionar: ótimo!
    ↓
Se não funcionar: restaure do backup
```

#### 2. Valide os Arquivos Antes de Usar
```bash
python3 main.py validate seu_arquivo.tr2
```

Se aparecer ✗, não use o arquivo no jogo.

#### 3. Use o Round-Trip Test
```bash
# Teste a ferramenta antes de confiar nela
python3 main.py extract original.tr2 teste.json
python3 main.py inject teste.json original.tr2 teste_saida.tr2
cmp original.tr2 teste_saida.tr2
```

Se forem idênticos, a ferramenta é segura.

#### 4. Não Modifique Arquivos Estruturais
Alguns arquivos `.tr2` contêm **dados do jogo** (nomes de inimigos, configurações), não textos:

```
base_obj_name      ← NÃO TRADUZA
en_trig_group      ← NÃO TRADUZA
en_base            ← NÃO TRADUZA
script_*           ← TRADUZA (estes têm diálogos)
```

A ferramenta reporta se um arquivo não é traduzível, então confie nela.

#### 5. Preserve as Tags HTML
```
❌ ERRADO:
Original: "Olá<br>Mundo"
Tradução: "Oi Mundo"

✅ CORRETO:
Original: "Olá<br>Mundo"
Tradução: "Oi<br>Mundo"
```

#### 6. Teste com Poucos Arquivos Primeiro
Não traduza tudo de uma vez. Comece com 1-2 arquivos:

1. Extraia e traduza um arquivo simples
2. Injete e teste no jogo
3. Se funcionar, continue com os outros
4. Se não funcionar, você só perdeu tempo em um arquivo

#### 7. Mantenha Cópias de Suas Traduções
```
traducoes/
├── 00000002.json           ← Sua tradução
├── 00000002.json.backup    ← Backup da tradução
└── 00000002_comentarios.md ← Notas pessoais
```

### Evitando Erros Comuns

#### ❌ Não fazer
- Deletar arquivos `.py` ou `.db` do projeto
- Alterar campos como `"id"` ou `"original"` no JSON
- Modificar arquivos estruturais (base_obj_name, etc)
- Usar aspas simples em vez de duplas no JSON

#### ✅ Fazer
- Fazer backups regularmente
- Validar antes de usar
- Testar com um arquivo pequeno primeiro
- Preservar formatação e tags HTML
- Manter o JSON bem formatado

---

## 🐛 Solução de Problemas

### Problema: "Python não encontrado"

```bash
python3 --version
# Se aparecer erro: "comando não encontrado"
```

**Solução:**
- Python não está instalado ou não está no PATH
- Instale Python (veja a seção "Requisitos e Instalação")
- Tente usar `python` em vez de `python3` no Windows

### Problema: "Flask não instalado"

```bash
python3 main.py extract arquivo.tr2
# Erro: ModuleNotFoundError: No module named 'flask'
```

**Solução:**
```bash
pip3 install flask
```

### Problema: "Arquivo não encontrado"

```bash
python3 main.py extract /caminho/errado/arquivo.tr2
# Erro: FileNotFoundError
```

**Solução:**
- Verifique o caminho do arquivo
- Use caminhos absolutos: `C:\Users\Lucas\arquivo.tr2` (Windows)
- Ou navegue até a pasta correta com `cd` antes de executar

### Problema: "Arquivo JSON inválido"

```bash
python3 main.py inject traducoes.json arquivo.tr2
# Erro: JSONDecodeError
```

**Solução:**
- Abra o JSON em um editor de texto
- Verifique se não há aspas faltando ou vírgulas mal colocadas
- Use um validador JSON online (copy-paste do conteúdo)
- Certifique-se de salvar como UTF-8

### Problema: "Arquivo .tr2 corrompido"

```bash
python3 main.py validate arquivo.tr2
# ✗ Arquivo inválido
```

**Solução:**
- O arquivo foi corrompido durante a tradução
- Use o arquivo original de novo
- Tente fazer uma novo round-trip test
- Se o teste passar, a ferramenta é confiável (o problema foi outro)

### Problema: "Jogo não inicia com o arquivo traduzido"

**Possíveis causas:**
1. Arquivo copiado para pasta errada
2. Nome do arquivo não é exatamente igual ao original
3. Arquivo corrompido ou não validado
4. Encoding diferente (improvável, mas possível)

**Soluções:**
1. Verifique a localização do arquivo
2. Renomeie para ter o mesmo nome do original
3. Execute `validate` antes de usar
4. Restaure do backup e tente novamente

### Problema: "Tradução não aparece no jogo"

**Possíveis causas:**
1. O arquivo não foi copiado corretamente
2. O jogo carregou o arquivo antigo da memória
3. O arquivo foi copiado para uma pasta errada

**Soluções:**
1. Verifique se o arquivo está em `data/text`
2. **Feche completamente o jogo** e reabra (não apenas reinicie)
3. Limpe o cache do jogo (se houver pasta `cache` do jogo, delete-a)
4. Verifique se os outros arquivos originais ainda estão lá

---

## ❓ Perguntas Frequentes

### P: Posso traduzir para um idioma diferente de português?

**R:** Sim, completamente! A ferramenta não está limitada ao português. Você pode:
- Traduzir para espanhol, italiano, alemão, etc.
- O encoding UTF-8 suporta qualquer idioma
- Basta preencher o campo `"translated"` com o texto no idioma desejado

### P: Se o arquivo tiver 1000 strings, preciso traduzir todas?

**R:** Não! Você pode:
- Traduzir parcialmente (deixar algumas em branco)
- As strings não traduzidas ficarão no idioma original (francês)
- Voltar depois para traduzir o resto
- Não há limite de tempo ou tentativas

### P: Posso importar a mesma pasta de arquivos duas vezes?

**R:** Sim. Reimportar:
- Preserva todas as traduções já feitas
- Atualiza dados do arquivo (strings originais, encoding)
- É útil se o jogo foi atualizado

### P: Strings com tags como `<br>` ou `<b>` — devo mantê-las?

**R:** **Sim, obrigatoriamente!**

```
❌ ERRADO:
Original: "Olá<br>Mundo"
Tradução: "Oi Mundo"

✅ CORRETO:
Original: "Olá<br>Mundo"
Tradução: "Oi<br>Mundo"
```

Essas tags controlam formatação no jogo. Removê-las pode quebrar a aparência do texto.

### P: Posso editar os arquivos `.py` para melhorar a ferramenta?

**R:** Se você sabe programar em Python, sim! Mas:
- Não é necessário para traduzir
- Qualquer erro pode quebrar a ferramenta
- Faça backup antes de modificar
- Se não souber programar, deixe como está

### P: O jogo oficial é bom? Vale a pena traduzir?

**R:** Sim! **God Eater Resurrection** é um excelente jogo:
- Ação rápida e envolvente
- Muita personalização de personagens
- Multiplayer co-op divertido
- Histórias interessantes
- Agora em português, fica ainda melhor!

### P: Preciso de uma conexão com a internet?

**R:** Não. Tudo funciona **offline**:
- Python roda localmente
- A interface web é acessível apenas no seu computador
- Nenhum dado é enviado para a internet
- Sua tradução fica segura

### P: Quanto tempo leva para traduzir um arquivo?

**R:** Depende:
- Um arquivo pequeno (50 strings): 30-60 minutos
- Um arquivo médio (200 strings): 2-3 horas
- Um arquivo grande (500+ strings): 4-8 horas

Com a interface web, você pode traduzir enquanto vê o progresso em tempo real.

### P: Se eu cometer um erro na tradução, posso corrigir?

**R:** Sim, facilmente:
- A Interface web salva automaticamente
- Você pode voltar a qualquer hora e editar
- A CLI também preserva suas mudanças
- Nada é permanente até você copiar o arquivo para o jogo

### P: Qual é a diferença entre usar a interface web e a CLI?

**R:**

| Aspecto | Interface Web | CLI |
|---------|---------------|-----|
| Facilidade | ⭐⭐⭐⭐⭐ | ⭐⭐⭐ |
| Visualização | Muito boa | Texto |
| Salvamento | Automático | Manual |
| Velocidade | Rápido | Rápido |
| Para iniciantes | Recomendado | Não tanto |
| Para especialistas | OK | Preferido |

Recomendamos a interface web para maioria das pessoas.

### P: Os arquivos traduzidos funcionam em multiplayer online?

**R:** Provavelmente **não** em servidores públicos:
- Modificar arquivos do jogo pode ser considerado cheating
- Alguns servidores verificam integridade de arquivos
- Use apenas em servidor local ou privado

Mas o jogo em **single-player funciona perfeitamente** com arquivos traduzidos.

### P: Há limite de quantos arquivos posso traduzir?

**R:** Não. Você pode traduzir:
- 1 arquivo
- Todos os 10+ arquivos do jogo
- Cria mais arquivos customizados (se souber extrair de mods, etc)

Não há limite técnico.

### P: O projeto é seguro? Posso confiar?

**R:** Sim! O projeto é **open-source** (código aberto), o que significa:
- Qualquer pessoa pode revisar o código
- Se houvesse malware, seria detectado
- A ferramenta foi testada por vários usuários
- Você pode fazer o round-trip test para verificar por si mesmo

### P: E se algo der terrivelmente errado?

**R:** Você tem sempre essas opções:

1. **Restaurar do backup:** Você fez um, certo? 😉
2. **Verificar integridade:** Execute `validate`
3. **Pedir ajuda:** Abra uma issue no repositório
4. **Reinstalar o jogo:** Steam → clique direito → "Reparar integridade"

O jogo não será danificado permanentemente.

---

## 📝 Conclusão

Parabéns! Agora você entende:

✅ Como o arquivo `.tr2` funciona internamente
✅ Como a engenharia reversa permite traduzir com segurança
✅ Como usar a interface web ou CLI
✅ Como instalar a tradução no jogo
✅ Como evitar erros e problemas
✅ Boas práticas para manter tudo seguro

**Próximos passos:**

1. Instale Python (se não tiver)
2. Instale Flask: `pip3 install flask`
3. Navegue até a pasta do projeto
4. Execute `./start.sh` (ou `python3 app.py`)
5. Acesse `http://localhost:5000`
6. Importe seus arquivos `.tr2`
7. Comece a traduzir! 🎮

**Dúvidas?**
- Releia a seção relevante deste tutorial
- Veja a seção "Solução de Problemas"
- Abra uma issue no repositório do projeto

Boa sorte com sua tradução! 🚀
