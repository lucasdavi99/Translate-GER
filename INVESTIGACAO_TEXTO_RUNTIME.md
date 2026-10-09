# Investigação: por que a tradução não aparecia no jogo

Notas da sessão de 2026-08-06/07. Resume o que foi consertado de verdade
(permanente, seguro) e o que foi investigado mas não chegou a uma solução
segura (patch de memória em tempo real).

## 1. Bug real e corrigido: formato `.tr2` estava errado

O `tr2_parser.py`/`tr2_injector.py` originais tratavam o `.tr2` como uma
lista plana de strings com uma pointer table simples. O formato real
(confirmado contra o código-fonte do GECV — https://github.com/HaoJun0823/GECV,
`GECV II/GECV_EX/TR2/TR2Reader.cs` e `TR2Writer.cs`) é uma **tabela de
colunas**:

- Header (0x40 bytes): magic `.tr2` + versão, `table_name` (48 bytes),
  offset/count da tabela de colunas.
- Tabela de índice de colunas: por coluna, `id/offset/magic/csize/usize`
  (20 bytes cada).
- Contador global de linhas (formato PC): `count:i32` + `count*i32` ids.
- Uma "coluna" por bloco de dados: nome (48b), campos de serial (16b),
  tipo (48b, ex. `UTF-8`), flags, **array_size** (quantos valores por
  célula), contagem de células, array de offsets relativos, dados, e um
  **`last_mark`** final + 4 bytes zero + **padding obrigatório até
  múltiplo de 16 bytes**.

O bug: o injetor antigo nunca recalculava esse padding de alinhamento nem
o `last_mark` quando o texto traduzido mudava de tamanho — o jogo valida
isso ao carregar e rejeitava silenciosamente o bloco, caindo de volta pro
texto original. Foi por isso que toda tentativa de tradução "sumia" mesmo
com os bytes certos gravados no `.qpck`.

**Correção**: `tr2_parser.py`, `tr2_injector.py` e `validators.py` foram
reescritos seguindo o formato real, com suporte a múltiplas colunas por
arquivo (a maioria dos arquivos reais do jogo tem mais de uma coluna).
Testado com sucesso em 1500+ arquivos reais extraídos do `data.qpck`
(parse + round-trip sem tradução + round-trip com tradução de tamanho
diferente), sem nenhuma falha de alinhamento.

Também corrigido em `app.py`: a recompilação de `.qpck` pela interface web
injetava a tradução no caminho salvo no banco (que pode ser uma pasta
temporária de upload), não necessariamente na pasta de extração usada pra
empacotar o `.qpck` final — agora localiza o arquivo certo pelo nome
canônico `NNNNNNNN_HASH.tr2` dentro da pasta de extração informada.

## 2. Descoberta: nem todo texto vem do `.qpck` em tempo de execução

Mesmo com o `.qpck` tecnicamente correto (verificado byte a byte,
alinhado, sem duplicata em `bin.qpck`/`bin_patch.qpck`/`conf.qpck`, sem
Steam Cloud interferindo), o texto continuava aparecendo em inglês no
jogo. Isso levou a escanear a memória do processo `GER.exe` rodando:

- **Texto de sistema/rótulos** (ex: nomes de personagens como "Sakaki")
  está fixo como string literal dentro do próprio `GER.exe` — confirmado
  encontrando "Sakaki"/"God Eater" na imagem estática do módulo em
  memória (offset `0x400000` a `0x49db000`).
- **Diálogo de história/NPC** (o caso testado: "Get on with it!...", "Go
  up the stairs and take the Section Elevator...") **não** está fixo no
  EXE — só aparece em memória (heap) quando a cena/diálogo está
  ativo na tela. Isso é consistente com vir do `.qpck` e ser carregado
  sob demanda.
- Achamos os dois endereços fixos que guardam o **ponteiro** pro texto
  "atual" do diálogo: **`0x1AD034`** e **`0x1AD04C`** (endereços
  absolutos de processo, não relativos ao módulo — parecem pertencer a
  um módulo/heap carregado num endereço baixo e fixo, sem ASLR). Esses
  dois endereços mudam de valor a cada fala nova, mas o endereço *onde*
  o ponteiro fica é sempre o mesmo.

Isso ainda não explica por que o `.qpck` corrigido não aparece no jogo —
seria o próximo fio a puxar (por que o carregamento de diálogo não reflete
o `.qpck` atual: cache, ordem de carregamento, ou outro bug ainda não
identificado).

## 3. Tentativas de patch em tempo real (não deu certo com segurança)

Ideia: interceptar a escrita nesses dois endereços e trocar o ponteiro
pelo texto traduzido antes do jogo desenhar a tela.

- **Polling externo em Python** (`mem_watch.py`), mesmo sem `sleep`
  nenhum entre checagens: não conseguiu vencer a corrida — o jogo
  consome a string (constrói os glyphs) essencialmente no mesmo instante
  em que grava o ponteiro.
- **Debugger externo com breakpoint de hardware** (`mem_debug_hook.py`):
  tecnicamente a abordagem certa (breakpoint de dados trava a CPU *antes*
  da próxima instrução rodar), mas como o script Python roda como
  processo **64-bit** e o jogo é **32-bit** (WOW64), é preciso usar
  `Wow64GetThreadContext`/`Wow64SetThreadContext` em vez das versões
  normais — o script original usava as erradas, então os breakpoints
  nunca armavam de verdade (zero interceptações). Depois de corrigir isso,
  o jogo **crashou** ao tentar de novo.
- **DLL nativa 32-bit rodando dentro do processo** (`GECV_PROXY_DIALOG`,
  código em
  `C:\Users\Usuario\Downloads\GECV-OLD-master\GECV-OLD-master\GECV_PROXY_DIALOG\`):
  evita o problema de WOW64 (roda nativamente em 32-bit), usa
  `AddVectoredExceptionHandler` + breakpoint de hardware pra interceptar
  a escrita dentro do próprio processo. Compilou e carregou certinho (log
  confirmou "Setup complete"), mas **o jogo passou a não abrir mais** —
  crash na inicialização, antes mesmo do menu. Suspeita: mistura de
  `__try/__except` (SEH) com objetos C++ (`std::string`) com destrutor
  dentro do mesmo bloco protegido é uma combinação arriscada/não
  totalmente segura no MSVC sem `/EHa`, e pode ter corrompido a pilha.

**Os dois DLLs de teste e os logs foram removidos da pasta do jogo** — o
jogo está de volta ao estado normal (sem nenhuma injeção).

## 4. Onde estão as coisas

- `tr2_parser.py` / `tr2_injector.py` / `validators.py` / `constants.py`
  — reescritos e funcionais, parte permanente do projeto.
- `app.py` — corrigido o bug de pasta na recompilação de `.qpck`.
- `mem_scan.py` — escaneia a memória de um processo em busca de uma
  string e de ponteiros pra ela. Seguro (só lê memória).
- `mem_watch.py` — polling externo que tenta trocar o ponteiro quando
  detecta mudança. Seguro (só `ReadProcessMemory`/`WriteProcessMemory`
  normais), mas não funciona por causa da corrida.
- `mem_debug_hook.py` — debugger externo com breakpoint de hardware.
  **Já causou um crash do jogo.** Usar com cautela, e só depois de
  revisar a lógica de contexto/exceção.
- `C:\Users\Usuario\Downloads\GECV-OLD-master\GECV-OLD-master\GECV_PROXY\`
  e `GECV_PROXY_DIALOG\` — os projetos C++ compilados durante a sessão
  (o carregador `dinput8.dll` e o plugin de interceptação). **A versão
  atual do `GECV_PROXY_DIALOG` trava o jogo na abertura** — precisa de
  revisão (provavelmente separar o `__try/__except` de qualquer objeto
  C++ com destrutor, testar sem otimização, e validar a lógica de
  suspend/resume de thread com mais cuidado) antes de tentar de novo.
- `G:\...\GOD EATER RESURRECTION\data_ptbr.qpck` — versão do `data.qpck`
  com a entrada de teste (fala de combate) já corrigida no formato novo,
  gerada com o injetor corrigido. Não é o `data.qpck` ativo do jogo.

## 5. Próximos passos possíveis (se retomar)

1. Entender por que o diálogo carregado em memória não reflete o
   `.qpck` corrigido — isso pode ser mais simples de resolver que o
   patch em tempo real, e se resolvido pode tornar toda a abordagem de
   patch de memória desnecessária.
2. Se for realmente preciso patch em tempo real: revisar
   `GECV_PROXY_DIALOG/dllmain.cpp` com mais cuidado antes de testar de
   novo (idealmente com um depurador de verdade anexado, não direto no
   jogo do usuário) — ou considerar usar o patch chinês pronto (mod
   "Chinese Translation for GER" no Nexus, grupo CODE EATER) como base e
   só trocar o conteúdo chinês por português, já que a infraestrutura
   deles é comprovadamente funcional.

## 6. Atualização (2026-10-09): resolvido sem patch em tempo real e sem o mod chinês

- O texto embutido no `GER.exe` é traduzido com um patch estático no próprio
  arquivo (`exe_text.py`, `main.py exe-apply`): o texto PT-BR vai para uma
  seção nova `.ptbr` e só os ponteiros EN da tabela de mensagens são
  redirecionados. Os endereços `0x1AD034`/`0x1AD04C` e as DLLs de hook não são
  mais necessários. Testado no jogo: o exe modificado abre normalmente.
- Os itens do menu inicial e do menu de opções são imagens no `bin.qpck`
  (`texture_tool.py`, `main.py tex-import`). Detalhes nas seções 6 e 7 do
  README.
- O mod chinês serviu só de referência (comparação de arquivos); o que foi
  aprendido com ele está salvo em `textures_ptbr/texturas_alteradas_mod_chines*.tsv`.
