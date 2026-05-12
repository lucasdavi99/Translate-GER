# Tutorial — God Eater Resurrection Tradutor

Ferramenta para traduzir os arquivos `.tr2` do jogo God Eater Resurrection (PC). Possui interface web e linha de comando.

---

## Sumário

1. [Requisitos](#requisitos)
2. [Iniciando a interface web](#iniciando-a-interface-web)
3. [Importando arquivos](#importando-arquivos)
4. [Traduzindo strings](#traduzindo-strings)
5. [Exportando arquivos](#exportando-arquivos)
6. [Linha de comando (CLI)](#linha-de-comando-cli)
7. [Perguntas frequentes](#perguntas-frequentes)

---

## Requisitos

- Python 3.8 ou superior
- Flask (`pip install flask`)
- Os arquivos `.tr2` originais do jogo

---

## Iniciando a interface web

Execute no terminal dentro da pasta do projeto:

```bash
./start.sh
```

Ou diretamente:

```bash
python3 app.py
```

Acesse no navegador: **http://localhost:5000**

---

## Importando arquivos

Antes de traduzir, você precisa importar os arquivos `.tr2` para o banco de dados.

1. Clique em **Importar** na barra lateral (botão no topo esquerdo).
2. Digite o **caminho completo da pasta** que contém os arquivos `.tr2`.
   - Exemplo: `/home/usuario/GodEater/data/text`
3. Clique em **Iniciar Importação**.
4. Acompanhe o progresso na barra que aparece no modal.

> A importação é feita em segundo plano. Você pode fechar o modal e continuar usando a ferramenta enquanto ela termina.
>
> Arquivos estruturais (não traduzíveis) como `base_obj_name`, `en_trig_group` e `en_base` são registrados automaticamente e ignorados na listagem de tradução.

---

## Traduzindo strings

### Navegando pelos arquivos

- A barra lateral esquerda lista todos os arquivos traduzíveis.
- Use a **caixa de busca** para filtrar por nome de arquivo ou campo de nome interno.
- Clique em **Não traduzidos** para mostrar apenas arquivos com strings pendentes.
- Clique em qualquer arquivo para abrir o editor.

### Indicadores de progresso

Cada arquivo na lista exibe:
- Uma **barra de progresso** indicando o percentual traduzido.
- Um **pill** colorido:
  - Verde **DONE** — todas as strings traduzidas.
  - Amarelo **parcial** — tradução em andamento.
  - Cinza (sem pill) — nenhuma string traduzida.

O **anel circular** no cabeçalho mostra o progresso global de todas as strings.

### Editando traduções

O editor exibe as strings em duas colunas:

| # | Original | Tradução |
|---|----------|----------|
| Índice da string | Texto original do jogo | Campo editável |

- Clique em qualquer campo de tradução e digite o texto.
- As **tags HTML** como `<br>`, `<b>`, `</b>` aparecem destacadas no original — preserve-as na tradução.
- Strings **vazias** no original são exibidas em cinza escuro e não contam para o progresso.

### Salvamento automático

As traduções são **salvas automaticamente** 600 ms após você parar de digitar. Não há botão de salvar.

### Navegação por teclado

| Tecla | Ação |
|-------|------|
| `Tab` | Próxima string |
| `Shift+Tab` | String anterior |

---

## Exportando arquivos

### Exportar um único arquivo

1. Selecione o arquivo na barra lateral.
2. Clique em **Exportar** no cabeçalho do editor (botão no topo direito da área de edição).
3. O arquivo `<nome>_ptbr.tr2` será baixado automaticamente.

### Exportação em lote

Para exportar todos os arquivos que possuem ao menos uma tradução:

1. Clique em **Exportar Tudo** na barra lateral.
2. Digite o **caminho completo da pasta de destino**.
   - Exemplo: `/home/usuario/GodEater/output`
3. Clique em **Iniciar Exportação**.
4. Acompanhe o progresso. Ao terminar, os arquivos `.tr2` traduzidos estarão na pasta informada.

> Os arquivos exportados têm o mesmo nome do original (sem sufixo `_ptbr`) para facilitar a substituição na pasta do jogo.

---

## Linha de comando (CLI)

Para quem preferir trabalhar sem a interface web.

### Extrair strings para JSON

```bash
python3 main.py extract arquivo.tr2
python3 main.py extract arquivo.tr2 saida.json
```

Gera um JSON com todas as strings. Preencha o campo `"translated"` manualmente:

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

### Injetar traduções

```bash
python3 main.py inject traducoes.json original.tr2
python3 main.py inject traducoes.json original.tr2 saida.tr2
```

Os ponteiros são **recalculados automaticamente**, mesmo que as strings traduzidas sejam maiores ou menores que as originais. Uma validação é executada automaticamente ao final.

Para pular a validação:

```bash
python3 main.py inject traducoes.json original.tr2 --no-validate
```

### Validar um arquivo

```bash
python3 main.py validate arquivo.tr2
```

### Teste de integridade (round-trip)

Para verificar que a ferramenta não altera arquivos sem tradução:

```bash
python3 main.py extract original.tr2 test.json
python3 main.py inject test.json original.tr2 roundtrip.tr2
cmp original.tr2 roundtrip.tr2   # sem saída = arquivos idênticos
```

---

## Perguntas frequentes

**O arquivo não aparece na lista após a importação.**
Verifique se o arquivo é traduzível. Arquivos estruturais (nomes de objetos, dados de inimigos) são importados mas não aparecem na listagem padrão.

**A tradução não está sendo salva.**
O salvamento acontece automaticamente após 600 ms de inatividade no campo. Verifique se o servidor Flask está rodando.

**O jogo não carrega o arquivo exportado.**
Certifique-se de que o arquivo foi copiado para a pasta correta no diretório do jogo e que substituiu o original.

**Posso importar a mesma pasta mais de uma vez?**
Sim. Reimportar preserva todas as traduções existentes — apenas dados do arquivo (strings originais, encoding) são atualizados.

**As strings têm tags como `<br>` ou `<b>`. Preciso mantê-las?**
Sim. Essas tags controlam formatação dentro do jogo e devem ser preservadas na tradução na mesma posição em que aparecem no original.
