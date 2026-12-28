# RC17 e RC18 · Prova locale del Loop Transformer

28 dicembre 2026 · Gufo Suite EVO-X3 Hybrid · Windows x64

**Scelta consigliata — RC18 con loop spento per il contesto lungo.** Nel test sintetico la gestione degli esperti consente di superare 30 token/s fino a 1M anche senza alterare la profondità del modello. Adaptive resta sperimentale. Nei 12 quesiti principali il punteggio è invariato. Le singole risposte possono peggiorare.

## Velocità e soglia di arresto

RC18 Adaptive ha riempito la finestra con 999.920 token in ingresso e 80 generati. Ultima misura a finestra piena — 32,91 token/s sul client e 33,40 nel motore. Minimo fra tutti i punti e i due contatori — 32,91 token/s. La RC17 si è fermata a 949.975 token con 27,03 token/s lato client e 27,4 nel motore.

IronClad Dual Q6_K, Radeon 8060S, DFlash2, KV FP16, una sessione, capacità 1.000.000. Prova progressiva con riuso del prefisso, generazione numerica predicibile di 80 token, temperatura zero, seed 10 e ragionamento disattivato. La velocità sul client misura i 79 intervalli dal primo testo al termine. Soglia di arresto a 30 token/s o meno su uno dei due contatori. Il prefill riguarda solo i token nuovi. Un singolo percorso per versione non garantisce il minimo su altri carichi o in esecuzioni ripetute.

| Ingresso | Nuovi | RC17 tk/s | RC18 Off | RC18 Adaptive | Prefill RC17 | Prefill Off | Prefill Adaptive |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 8.000 | 8.000 | 159,65 | 158,50 | 151,58 | 1893,30 | 1901,70 | 1845,50 |
| 259.742 | 251.551 | 161,90 | 161,48 | 158,75 | 1847,10 | 1846,90 | 1784,90 |
| 499.980 | 29.817 | 162,95 | 163,07 | 155,86 | 1635,70 | 1653,10 | 1601,40 |
| 599.920 | 19.748 | 125,59 | 126,58 | 119,80 | 1477,30 | 1496,70 | 1441,50 |
| 749.977 | 24.812 | 78,57 | 78,90 | 76,92 | 1297,90 | 1300,20 | 1261,30 |
| 799.983 | 24.812 | 57,39 | 63,89 | 64,28 | 1241,70 | 1261,70 | 1201,70 |
| 849.976 | 24.812 | 48,82 | 58,62 | 57,07 | 1167,30 | 1243,60 | 1189,00 |
| 899.982 | 24.812 | 35,54 | 53,20 | 56,19 | 1114,40 | 1153,40 | 1155,40 |
| 924.972 | 24.799 | 30,86 | 42,77 | 44,14 | 1092,80 | 1107,70 | 1086,30 |
| 949.975 | 24.812 | 27,03 | 42,35 | 42,49 | 1047,80 | 1134,30 | 1098,10 |
| 974.978 | 24.812 | — | 43,28 | 45,06 | — | 1129,90 | 1092,10 |
| 999.920 | 24.751 | — | 36,48 | 32,91 | — | 1091,00 | 1051,40 |


La prima build RC18 ha perso il contesto GPU durante il prefill verso 950k appena dopo la mappatura del sesto strato. La build B sincronizza la migrazione della KV, limita a quattro gli strati mappati in RAM e verifica un margine di 5,5 GiB all’allocazione. Ha completato il test con un minimo di 31,16 token/s. Il binario finale applica questa politica di memoria anche a loop spento. Il CSV riporta tutte le misure concluse, inclusi i tentativi precedenti.

Con il loop spento, a finestra piena la RC18 ha misurato 36,48 token/s lato client e 37,10 lato motore. Confrontando i due profili a 950k con RC17 si rileva il beneficio della gestione degli esperti anche senza ripetere gli strati.

## Qualità con ragionamento attivo

Sottoinsieme locale di LongBench v2. Prove identiche per domanda, testo completo, istruzioni di Accurata, risposta a scelta vincolata in JSON, temperatura 0,1, seed 42 e cache del prompt disabilitata. A usa high nativo con 1.024 token di ragionamento. Gli altri gruppi usano xhigh con 3.840 token di ragionamento e 512 riservati alla risposta. A ogni passo si controllano la firma del prompt, il conteggio di ingresso e il budget. Il riferimento usa le misure salvate con il motore e il gateway Accurata confluiti in RC17. Il campione ha già orientato lo sviluppo e non misura l’accuratezza a 1M.

| Modello | Serie | RC17 | RC18 | Generazione minima RC18 | Tempo RC17 | Tempo RC18 |
|---|---|---:|---:|---:|---:|---:|
| IronClad | Serie principale | 9/12 | 9/12 | 58,20 | 1124,55 s | 1160,66 s |
| IronClad | Tre casi aggiuntivi | 2/3 | 3/3 | 57,50 | 122,76 s | 132,86 s |
| Qwen4 Standard | Serie principale | 9/12 | 9/12 | 50,60 | 1112,85 s | 1061,09 s |
| Qwen4 Standard | Tre casi aggiuntivi | 3/3 | 2/3 | 58,30 | 142,57 s | 137,20 s |


La serie principale di IronClad ha un recupero sul caso 257 e una regressione sul 227. La riduzione del contributo del loop da 1/8 a 1/16 sul caso 227 ha confermato la risposta errata ed è stata scartata. Qwen4 Standard mantiene gli stessi esiti nelle dodici domande principali. I tre casi aggiuntivi sono ripetizioni di domande già usate per RC17.

La serie principale con loop attivo è stata eseguita sulla build B. Il profilo finale è stato ricontrollato sui casi riportati sotto. Il binario finale aggiunge la gestione degli esperti a loop spento. La correzione della memoria interviene oltre le lunghezze LongBench esaminate. Tre richieste supplementari IronClad sono state ripetute con il gateway di riferimento dopo una differenza nella configurazione di prova.

| Binario finale | Loop | Caso | Token | Attesa | Scelta | Generazione tk/s |
|---|---|---:|---:|---|---|---:|
| IronClad | off | 227 | 357.046 | C | C | 69,90 |
| IronClad | adaptive | 282 | 30.449 | C | C | 57,50 |
| IronClad | adaptive | 338 | 24.536 | C | C | 76,00 |
| IronClad | adaptive | 97 | 34.058 | C | C | 99,40 |
| IronClad | adaptive | 257 | 123.175 | B | B | 56,90 |
| IronClad | adaptive | 227 | 357.046 | C | A | 67,50 |
| Qwen4 Standard | off | 282 | 30.449 | C | C | 56,00 |
| Qwen4 Standard | adaptive | 282 | 30.449 | C | B | 55,20 |


Con il loop spento, la build finale ha recuperato 2/2 risposte peggiorate con Adaptive. I casi aggiuntivi riguardano le stesse domande per entrambi i modelli. Il caso 282 migliora per IronClad e peggiora per Qwen4 Standard.

## Implementazione e limiti

Il loop ripete il blocco di uno, due o tre strati Gated DeltaNet e MoE immediatamente prima della sesta attenzione completa. Conserva stati ricorrenti e rollback distinti, riusa i pesi e incorpora un ottavo della variazione residua. Il contatore di posizione dei token non avanza durante la ripetizione. I dieci strati di attenzione completa conservano la propria KV. Adaptive sceglie la profondità alla partenza, quindi a 1M esegue il profilo Light, con 41 passaggi su 40 strati fisici. Le prove sono senza LoRA, MTP o Vulkan.

La generazione numerica sintetica può avere un’accettazione delle proposte molto più alta di una conversazione. I token/s della prova fino a 1M non costituiscono un limite inferiore garantito per le risposte libere, il codice o i documenti complessi.

## Controllo dei profili

| Build | Profilo | Richiesta | Ingresso | Generazione tk/s | Codice recuperato |
|---|---|---|---:|---:|---|
| RC17 | off | iniziale | 1981 | 171,30 | Sì |
| RC17 | off | ripresa | 2140 | 204,00 | Sì |
| RC18 | off | iniziale | 1981 | 170,80 | Sì |
| RC18 | off | ripresa | 2140 | 199,80 | Sì |
| RC18 | adaptive | iniziale | 1981 | 164,50 | Sì |
| RC18 | adaptive | ripresa | 2140 | 192,70 | Sì |
| RC18 | balanced | iniziale | 1981 | 162,50 | Sì |
| RC18 | balanced | ripresa | 2140 | 188,90 | Sì |
| RC18 | deep | iniziale | 1981 | 160,60 | Sì |
| RC18 | deep | ripresa | 2140 | 187,70 | Sì |

[Velocità per passo](rc18-speed.csv) · [Qualità per domanda](rc18-quality.csv)
