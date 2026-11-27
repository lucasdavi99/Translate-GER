# Guia de estilo — tradução PT-BR do God Eater 2 Rage Burst

Regras que mantêm as traduções consistentes entre lotes. Atualizar sempre que aparecer um termo novo.

## Princípios
- PT-BR natural, de jogo/anime: contrações ("pra", "tá") só nos personagens informais; nada de português de
  manual. Fidelidade ao sentido e ao jeito de falar do personagem antes de encurtar.
- Nomes próprios, apelidos de unidade e lugares **não se traduzem** (Fenrir, Friar, Blood, God Arc, Aragami).
- Marcadores do jogo ficam como estão: `<@>` (espera tecla), `<br>`/`\n` (quebra), `%d`, `{..}`.
  O `traduzir_lote.py` reajusta as quebras se a linha passar da caixa (Event 70 col., legenda 80 col.).
- Legendas de cena (`caption_text`) podem ficar mais longas que o inglês: o tempo é estendido sozinho
  (comando `duracoes`), até onde cabe antes da próxima legenda.
- Reticências e "--" do original são mantidos; travessão longo "—" não (a fonte do jogo pode não ter).

## Glossário (herdado do GER e do exe já traduzido)
| Inglês | PT-BR |
|---|---|
| Aragami | Aragami |
| God Arc / God Eater | God Arc / God Eater |
| God Arc Soldier | Soldado God Arc |
| Fenrir | Fenrir |
| Far East Branch / Glasgow Branch | Filial do Extremo Oriente / Filial de Glasgow (nunca "Sucursal") |
| Defense Unit | Unidade de Defesa |
| Blood (unit) / Blood Unit / Blood Special Forces | Blood / Unidade Blood / Forças Especiais Blood |
| Blood Art(s) (BA) | Arte(s) de Sangue (AS) |
| Blood Bullet (BB) | Bala de Sangue (BS) |
| Blood Power | Poder de Sangue |
| Blood Rage | Blood Rage |
| Director / Captain / Doctor / Miss / Mr. | Diretor(a) / Capitão / Doutor(a) / Senhorita / Sr. |
| Cadet Second Class | Cadete de Segunda Classe |
| satellite base(s) | base(s)-satélite |
| Den (cidade protegida) | Toca (como no GER: "Portão da Toca") |
| Bias Factor / Bias Field | Fator Bias / Campo Bias |
| Ghetto / Outer Ghetto | Gueto / Gueto Externo |
| red rain / black plague | chuva vermelha / peste negra |
| R&D | P&D |
| Lv | Nv |

## Vozes (como cada um fala)
- **Julius Visconti** (Capitão do Blood): formal, grandiloquente, calmo; "vocês", frases completas, sem gíria.
- **Rachel Claudius**: elegante e teatral, tom de quem já sabe o final; vocabulário refinado ("precisamente").
- **Nana Kozuki**: animada, exagerada ("super", "tipo", "demais"); hesita com "e-", "h-".
- **Romeo Leoni**: fã empolgado, hiperbólico, informal; grita e dramatiza.
- **Gilbert (Gil) McLane**: seco, direto, um pouco rude; frases curtas.
- **Fran**: secretária da Fenrir, educada e formal ("senhor", "por favor").
- **Dra. Leah**: severa, professoral. **Yuno Ashihara**: idol, doce e modesta.
- Personagens vindos do GER mantêm o tom já usado nas traduções do GER (Alisa, Kota, Soma, Lindow, Licca,
  Hibari, Tsubaki, Shun, Gina...). Novos personagens: o perfil é inferido da cena e acrescentado aqui.
