# Gufo Suite EVO-X3 Hybrid

**[3.0.0-rc.18 · Windows x64](https://github.com/ClaudioViarengo/gufo/releases/tag/v3.0.0-rc.18)**

[Windows x64](https://github.com/ClaudioViarengo/gufo/releases/download/v3.0.0-rc.18/Gufo-Suite-3.0.0-rc.18-Windows-x64.zip) · [Client x64](https://github.com/ClaudioViarengo/gufo/releases/download/v3.0.0-rc.18/Gufo-Suite-3.0.0-rc.18-Client-x64.zip) · [Source](https://github.com/ClaudioViarengo/gufo/releases/download/v3.0.0-rc.18/Gufo-Suite-3.0.0-rc.18-Source.zip) · [SHA-256](https://github.com/ClaudioViarengo/gufo/releases/download/v3.0.0-rc.18/SHA256SUMS.txt)

## RC18 · Prestazioni e qualità

**Loop Transformer è disattivato per impostazione predefinita.** La nuova gestione della memoria degli esperti funziona anche con Off. Il profilo Adaptive è sperimentale.

Su IronClad Dual Q6_K con Radeon 8060S, RC18 ha completato la finestra da un milione di token con 999.920 token in ingresso e 80 generati. A 949.975 token RC18 Off è passata da 27,03 a 42,35 token/s rispetto alla RC17 (+56,7%). La tabella riporta la generazione lato client in token/s.

| Token in ingresso | RC17 | RC18 Off | RC18 Adaptive |
|---:|---:|---:|---:|
| 499.980 | 162,95 | 163,07 | 155,86 |
| 849.976 | 48,82 | 58,62 | 57,07 |
| 899.982 | 35,54 | 53,20 | 56,19 |
| 949.975 | 27,03 | 42,35 | 42,49 |
| 999.920 | — | 36,48 | 32,91 |

Prova numerica progressiva con riuso del prefisso, DFlash2, KV FP16, una sessione e ragionamento disattivato. La RC17 si è fermata al primo risultato sotto 30 token/s. I valori sono misure di un singolo percorso per profilo. La velocità su una chat libera può essere inferiore.

**LongBench v2 con ragionamento attivo.** Su 12 domande selezionate fino a 357.046 token, RC17 e RC18 Adaptive hanno ottenuto 9/12 sia con IronClad sia con Qwen4 Standard Q6_K. Su altri tre casi, IronClad è passato da 2/3 a 3/3 e Qwen4 Standard da 3/3 a 2/3. Off ha recuperato i due casi peggiorati con Adaptive. Il campione non dimostra un vantaggio generale del loop e non misura la comprensione a 1M.

[Metodo e risultati](https://github.com/ClaudioViarengo/gufo/blob/v3.0.0-rc.18/docs/internal/models/qwen4-35b-a3b/rc18-results.md) · [Velocità per passo](https://github.com/ClaudioViarengo/gufo/blob/v3.0.0-rc.18/docs/internal/models/qwen4-35b-a3b/rc18-speed.csv) · [Qualità per domanda](https://github.com/ClaudioViarengo/gufo/blob/v3.0.0-rc.18/docs/internal/models/qwen4-35b-a3b/rc18-quality.csv)

Per provare il loop scegli **Generazione → Loop Transformer** e ricarica Qwen4 35B con una sola sessione, senza LoRA o MTP. Per la prova a 1M è stato attivato lo scarico dinamico dei pesi. Il pacchetto server comprende anche il client. Build Windows x64 non firmata, pesi esclusi.

### Profili e memoria

Light, Balanced e Deep ripetono rispettivamente gli ultimi uno, due o tre strati Gated DeltaNet prima della sesta attenzione completa. Su 40 strati fisici il motore esegue quindi 41, 42 o 43 passaggi. Lo stato ricorrente, la convoluzione e i dati per il rollback sono indipendenti per ogni passaggio. I pesi sono condivisi. Il motore incorpora un ottavo della variazione residua prodotta dal secondo passaggio. La cache KV delle dieci attenzioni complete resta FP16 nel profilo provato. DFlash2 segue gli indici aggiornati.

Adaptive sceglie la profondità alla partenza in base alla finestra configurata. Fino a 32.768 posizioni usa Deep, fino a 500.000 usa Balanced e oltre usa Light. La profondità resta fissa per la sessione. A contesto lungo, con scarico dinamico dei pesi, il motore può usare fino a quattro strati Q6_K mappati in RAM se resta un margine di almeno 5,5 GiB al momento dell’allocazione.

## Gufo Suite EVO-X3 Hybrid 3.0.0 RC17

Prerelease per Windows x64, non firmata. Il server include il client. I pacchetti non contengono pesi. Aggiorna il server per usare i nuovi profili di risposta.

### Qualità della risposta

In **Generazione → Qualità della risposta** scegli un profilo per il template. Il gateway lo applica a Chat Completions di solo testo senza strumenti. Il livello di ragionamento rimane indipendente.

- **Standard** è il valore iniziale e riserva spazio alla conclusione quando il modello supporta un budget separato.
- **Accurata** aggiunge la lettura guidata e controlli su date, ruoli e contraddizioni. Con livello automatico regola lo sforzo secondo la richiesta.
- **Massima** esegue una seconda lettura indipendente. Per i testi lunghi cerca una citazione nella fonte. Se le letture divergono può eseguire un terzo passaggio. In streaming attende la verifica prima di inviare il testo, fino a 4 MiB di dati accumulati. Oltre tale limite inoltra il flusso originale.

Per una singola richiesta usa `gufo_quality` con `standard`, `accurate` o `maximum` su `/v1/chat/completions`. Il gateway può riprovare una volta se la risposta è incompleta. In streaming il recupero è disponibile solo in Massima. Controlla `gufo_quality.status` nella risposta API. Una citazione trovata può comunque sostenere una conclusione sbagliata.

### Prove locali

Su 12 domande LongBench v2 fino a 357.046 token, IronClad Dual Q6_K è passato da 7/12 a 9/12 con Accurata. Qwen4 Standard Q6_K ha mantenuto 9/12. Su altre tre domande difficili, passando da Standard ad Accurata, IronClad ha mantenuto 2/3 e Qwen4 Standard è passato da 2/3 a 3/3. Le prove combinano guida e schema JSON. Il campione ridotto non stima il risultato sull’intero benchmark.

Su tre casi ripetuti per modello, Massima ha impiegato circa il doppio del tempo di Accurata con lo stesso risultato. Quattro verifiche su sei non hanno trovato la citazione esatta. La RC17 conserva il motore nativo della RC16 e i suoi limiti di velocità a contesto lungo. Il Loop Transformer resta fuori da questa versione.

## RC16 · Contesto e ragionamento


Prerelease per Windows x64, non firmata. Il pacchetto server comprende anche il client. I pesi dei modelli sono esclusi.

### Contesto lungo

Su Qwen4 35B A3B compatibile, attiva **Dynamic MoE weight offloading**, usa una sessione, KV FP16 e imposta **Context window** fino a **1.000.000**. I pesi degli esperti vengono letti a blocchi dal GGUF. Il motore può coinvolgere fino a 17 livelli sopra 600.000 token. La soglia iniziale dipende dalla memoria disponibile e ha un tetto di 516.096 posizioni. Con poca memoria l’avvio può essere rifiutato.

Il profilo sperimentale di IronClad Dual Q6_K ha completato richieste LongBench fino a 999.841 token in ingresso. La capacità non garantisce una velocità minima. In una prova separata di generazione numerica la velocità è scesa da 31,04 token/s a 925k a 27,67 token/s a 950k. A 1M non è garantita la stessa qualità delle risposte brevi.

### Livelli del modello

La GUI, OpenCode e il Banco prove mostrano i livelli distinti del modello. Auto indica il valore predefinito. In Qwen4 35B i livelli sono Low, High e XHigh. I preset precedenti con Minimal, Medium e Max mantengono lo stesso comportamento e vengono interpretati rispettivamente come Low, High e XHigh. Qwen3.8 usa Low, Medium e XHigh. Inkling 2 Mini usa Minimal, Low, Medium, High e XHigh. Il modello Qwen3 Coder 42B non offre ragionamento configurabile.

### Ragionamento e OpenCode

- Con un budget positivo, Qwen4 evita di chiudere il ragionamento al primo token. Anteprima e generazione usano la stessa selezione. Il modello può comunque ragionare poco o sbagliare.
- **Keep reasoning in history → On** permette al gateway di recuperare parti omesse dal client nella stessa conversazione. Le voci restano in RAM per un periodo limitato e possono aumentare l’uso del contesto. Off e Auto non abilitano questo recupero.
- I grafi HIP vengono invalidati al cambio della disposizione in memoria. I blocchi lunghi riusano i conteggi della GPU e il prefill ibrido riduce le copie degli input FP32.

### Lettura guidata facoltativa

Per i quesiti a scelta multipla con testo lungo, invia in `/v1/chat/completions` il campo facoltativo `gufo_focus_question` con la domanda già presente nell’ultimo messaggio utente di solo testo. Il gateway la ripete prima del documento, chiede di controllare le alternative e mantiene il testo completo. Se ometti il campo il comportamento della chat non cambia. Per riprodurre le prove difficili imposta `reasoning_effort` su `xhigh` e `reasoning_budget_tokens` su 4096.

### Verifiche

La prova iniziale LongBench v2 è stata interrotta dopo 23 risposte, 6 corrette. Nelle prove graduali con ragionamento attivo il gruppo facile ha ottenuto 3/3. Sul gruppo difficile la domanda ripetuta prima del testo ha portato il risultato da 1/3 a 2/3. La conferma su tre nuovi documenti più lunghi ha ottenuto 2/3. La successiva verifica su tre testi ancora più lunghi ha ottenuto 1/3. Un nuovo tentativo con JSON vincolato ha recuperato la risposta fuori formato senza cambiare il punteggio iniziale. Questi piccoli campioni non costituiscono un punteggio ufficiale. [Metodo e limiti](https://github.com/ClaudioViarengo/gufo/blob/v3.0.0-rc.16/docs/internal/models/qwen4-35b-a3b/rc16-longbench.md) · [Prove RULER precedenti](https://github.com/ClaudioViarengo/gufo/blob/746e51c5c55c649e6472d67d109d7a3dc0c7bca1/docs/internal/models/qwen4-35b-a3b/rc16-ruler.md)

Il gateway mantiene in memoria fino a otto conversazioni, 32 risposte e 65.536 caratteri di ragionamento per conversazione. Le voci scadono dopo 15 minuti di inattività e vengono rimosse al successivo accesso alla cache o alla chiusura del gateway. Il recupero non scrive file e non modifica la cronologia di OpenCode. In caso di modifica, cambio modello o cronologia non corrispondente, il motore può dover rielaborare il prompt.

## RC15 · Controlli per template e memoria

Nella dashboard locale seleziona un template e apri **Controlli del template e prompt effettivo** sotto System Prompt. Puoi regolare le soglie per le ripetizioni, i tentativi di recupero, il budget adattivo e le letture di OpenCode. Salva il template per applicare le regole alle richieste successive. Aggiorna anche il client per usare i nuovi controlli dei plugin.

Per Qwen4 35B la RC15 introduce opzioni sperimentali per la cache KV in RAM, la compressione Q8, lo scarico dinamico dei pesi e la gestione della memoria. Sono disattivate per impostazione predefinita. Con lo scarico della KV, le prime 260.000 posizioni restano sulla GPU. La parte eccedente usa la RAM. L’opzione SSD di emergenza consente di usare il disco per una parte limitata della cache quando la RAM scarseggia e può aumentare la latenza.

## RC15 · Recupero automatico e registro API

Nel registro **API** puoi filtrare le ultime 40 chiamate, aprire più risposte in linea e sospendere lo scorrimento. Il dettaglio mostra il livello ricevuto, il livello ricavato dalle regole del modello, il budget applicato e i token di ragionamento riportati dal motore. Un trattino indica un dato non disponibile.

Per le chiamate testuali compatibili a `/v1/chat/completions` il server gestisce quattro passaggi.

1. Rileva quattro blocchi ripetuti di 12–256 parole, anche con piccole sostituzioni.
2. Ferma la generazione ripetitiva e ricostruisce il contesto dalla richiesta originale. Il testo già trasmesso in streaming resta visibile.
3. Chiede al modello di distinguere fatti e ipotesi e di rivalutare la risposta senza ripetere azioni.
4. Avvia fino a tre inferenze interne senza strumenti. Solo per questi tentativi usa temperatura 0,85, min P 0,03, penalità di ripetizione 1,15 e finestra 2.048. Ogni tentativo è limitato a 1.536 token, di cui al massimo 512 per il ragionamento, rispettando limiti inferiori.

Il registro mostra il tentativo e l’esito. I tentativi non vengono concatenati nella cronologia. In caso di successo le metriche mostrate si riferiscono alla risposta di recupero. Il recupero non ripete chiamate a strumenti già emesse e non viene avviato per strumenti obbligatori, output strutturati o richieste riconosciute di aggiramento DRM. La rilevazione è euristica. La protezione preesistente delle sequenze di strumenti rimane separata e mantiene disponibili le operazioni quando i risultati cambiano.

**Aggiornamento:** usa lo ZIP Windows sul server. Per queste modifiche lato server non occorre reinstallare un client RC13 già abbinato.

## Libreria indipendente

Gufo cerca prima i componenti verificati nella propria libreria. La scansione automatica di LM Studio e il controllo della memoria restano disponibili. Puoi usare Gufo senza LM Studio quando tutti i componenti dei template sono locali. I file esterni non vengono spostati durante una scansione ordinaria.

### Trasferire i modelli senza duplicarli

1. Chiudi Gufo e scarica dalla memoria di LM Studio i modelli interessati.
2. Avvia `Models.cmd` nella cartella di Gufo, oppure scegli la modalità Server in `Install.cmd`. Nel menu dei modelli digita **M**.
3. Controlla i percorsi proposti. Digita **MOVE** solo se vuoi spostare gli originali dalla libreria esterna a Gufo. Per annullare premi Invio.
4. Al riavvio controlla il modello, il proiettore Vision e gli eventuali componenti DFlash2 in **Server → Gestione modelli**.

Il trasferimento riguarda i componenti del catalogo verificati con SHA-256 e usati dai template. Richiede lo stesso volume, rifiuta collegamenti e destinazioni in conflitto e non crea una seconda copia dei pesi. I file spostati non saranno più disponibili nella cartella di LM Studio. Gli altri file restano al loro posto. Le conversioni necessarie sono file distinti.

## Funzioni incluse

Estrai **tutto** lo ZIP prima di avviare `Install.cmd`, che si trova nella cartella principale. Lo ZIP Windows offre le modalità Server e Client. Sul secondo PC basta lo ZIP Client. Verifica gli archivi con `SHA256SUMS.txt`.

| Funzione | Come usarla |
| --- | --- |
| Ragionamento in OpenCode Desktop v2 | **Default (Template)** eredita la configurazione del server. **Auto** usa il valore automatico della famiglia. Puoi scegliere anche Minimal, Low, Medium, High, XHigh e Max. Con il ragionamento spento resta solo Default. Qwen4 raggruppa Minimal/Low, Medium/High e XHigh/Max. |
| Prompt per template | System Prompt e Negative Prompt hanno interruttori indipendenti e un massimo di 8.000 caratteri ciascuno. Il secondo descrive i comportamenti da evitare. |
| Ricerca NPU nel progetto | In Accelerazione puoi disattivarla per un solo template, indipendentemente da GPU Only. OpenCode conserva i comandi nativi. Le impostazioni generali di indicizzazione restano separate. |
| Monitoraggio | Performance mostra gli ultimi 15 minuti di ricerche remote separati dalle ricerche locali. Il server conta le richieste di embedding. Il client verifica i risultati sul proprio indice. |
| Anti-loop | GUFO suggerisce verifiche tramite script con limiti di tempo e tentativi. Dopo due cicli confronta le operazioni, dopo tre chiede una valutazione dei progressi. Se cambiano i risultati lascia disponibili gli strumenti. Dopo quattro cicli identici di azioni e risultati li sospende per una risposta. |

La dashboard indica lo stato anti-loop nel Launcher e nel dettaglio delle richieste API. Il controllo dello streaming Chat rileva anche blocchi di parole ripetuti nel testo o nel ragionamento. Le istruzioni di recupero sono rivolte al modello. Il rilevatore è euristico e può interrompere ripetizioni intenzionali.

### Prima di eliminare file da LM Studio

Gufo può usare direttamente i componenti esterni quando mancano nella libreria locale. Se cancelli il GGUF condiviso, il template resta configurato ma il modello non potrà essere ricaricato da quel percorso. Se rimuovi il proiettore `mmproj`, puoi perdere Vision anche quando i pesi principali sono nella cartella di Gufo. Controlla tutti i componenti in **Server → Gestione modelli**. Conserva una copia dei file che vuoi mantenere e verifica caricamento e Vision prima di eliminare gli originali.

## RC15 · Client automatico

Estrai lo ZIP Client sul secondo PC ed esegui **Install.cmd**. Per un aggiornamento il programma verifica i file prima di fermare il servizio locale, attende che le richieste siano terminate, verifica il processo, usa il comando di arresto autenticato e riavvia Gufo Client. Il server GPU non viene riavviato. L’abbinamento e le impostazioni esistenti vengono conservati.

Usando il provider Gufo in OpenCode, la cartella di lavoro attiva viene riconosciuta automaticamente per la ricerca NPU. Non occorre aggiungerla in Client.cmd. Il client può trasmettere al server abbinato estratti di sorgenti e nomi relativi dei file indicizzabili. Restano valide le esclusioni, le regole .gitignore e i percorsi riservati. Per limitarsi alle sole cartelle preautorizzate, imposta `auto_projects` a `false` in client.json e riavvia il client.

## RC15 · Launcher e menu Server

Il Launcher raccoglie modello, template, System Prompt, Negative Prompt, accelerazione, generazione, campionamento, memoria e adattatori del template. **Ferma modello** libera il modello e mantiene attivi gateway, dashboard e ricerca.

| Menu Server | Funzioni |
| --- | --- |
| Impostazioni server | Salvataggio separato di Turbo Brilliance e timeout Vision, connessioni API, ricerca OpenCode, indice, benchmark, diagnostica e arresto |
| Gestione modelli | Spazio locale ed esterno, origine, compatibilità, template e ultima prova misurata per modello |
| Configurazione LAN | Stato HTTPS e procedura guidata locale per abbinamento e firewall |
| Aggiornamenti | Confronto su richiesta con GitHub e con gli hash dei file pubblicati su Hugging Face |
| Ferma server | Conferma e chiusura del modello, della NPU e del launcher |

La gestione della libreria avviene sulla dashboard locale del server. Per installare o rimuovere ferma prima il modello. Il download si può mettere in pausa e riprendere dal file parziale, anche dopo un riavvio. La conversione e la verifica non sono interrompibili con Pausa. La rimozione richiede conferma ed elimina solo componenti del catalogo verificati nella libreria Gufo, escludendo file condivisi, collegamenti e modelli esterni. Le configurazioni dei template rimangono disponibili per la reinstallazione.

Lo spazio per modello può includere componenti condivisi. Il totale dei pesi di Gufo conta i file locali una sola volta. Per misurare le prestazioni, avvia il modello, apri la relativa riga e scegli **Esegui benchmark** a server libero. Il test esegue due passaggi a 4.096 token e può sostituire la cache. I file aggiornati a monte vanno validati prima di cambiare versione e non vengono sostituiti automaticamente.

## Stato in esecuzione e dati dei progetti

Aggiorna server e client dopo aver terminato le richieste in corso. La barra fissa mostra lo stato del motore, il modello e il nome del template di avvio anche quando la selezione del modulo è diversa.

- **Rimozione da OpenCode.** Ogni minuto il client legge il catalogo locale con la CLI OpenCode, includendo i progetti archiviati. Quando un progetto precedentemente riconosciuto scompare da due letture valide consecutive, il client invia al server una richiesta HTTPS con un identificatore casuale per cartella. In caso di errore mantiene la richiesta in coda e riprova. Chiudere una finestra, eliminare una singola chat o archiviare il progetto non equivale a eliminarlo dal catalogo.
- **Rimozione esplicita.** Se la versione di OpenCode si limita a nascondere o archiviare il progetto, oppure non espone un identificatore, chiudi OpenCode, esegui Stop-Client.cmd e poi `%LOCALAPPDATA%\Gufo Client\Elimina-dati-remoti.cmd`. Seleziona la cartella e conferma. Riavvia il client per inviare eventuali richieste rimaste offline. Una futura riapertura di una cartella autorizzata può generare nuovi dati.
- **Conservazione.** Il server rimuove le attività API, le anteprime write e le righe NPU identificabili del progetto. I contatori aggregati anonimi restano disponibili. L’indice FAISS e SQLite di un progetto remoto risiede sul client. I dati remoti in memoria scadono dopo più di 14 giorni senza interrogazioni o prima, alla chiusura del processo. Le nuove chat LAN disabilitano la cattura e la persistenza dei checkpoint condivisi, con possibile aumento dei tempi di prefill. I checkpoint e le copie storiche delle versioni precedenti non sono attribuibili in modo sicuro e non vengono cancellati indiscriminatamente.
- **Indici locali del server.** Il controllo avviene all’avvio e ogni minuto. Il server elimina soltanto gli indici gestiti sotto cache/projects e i relativi file SQLite ausiliari. Per gli indici precedenti senza una data affidabile il primo controllo avvia il periodo di 14 giorni. Le scansioni di manutenzione non rinnovano la scadenza. Le operazioni già in corso possono terminare. Il client conserva i sorgenti, gli indici locali e le sessioni OpenCode.

## Modelli e template

1. Nel **Launcher** scegli il modello. Il secondo elenco mostra solo i suoi template.
2. Scegli un template o usa **Nuovo template** per salvare una copia con un nome univoco. Regola il contesto, la generazione, l’accelerazione e il **System Prompt** nello stesso modulo. La selezione aggiorna i parametri senza caricare i pesi.
3. Salva e premi **Avvia modello**. Se un altro modello è in uso, attendi il termine della richiesta e scegli **Ferma modello** nel Launcher.

Ogni template ha il proprio prompt. Il gateway del server aggiunge il testo alle istruzioni del client per le richieste successive a `/v1/chat/completions` e `/v1/responses`. Il prompt iniziale è vuoto e disattivato. La modifica si effettua sul server locale. Non inserire segreti nei prompt. Il backup esportato localmente contiene anche i prompt.

Nel catalogo `GET /v1/models` ogni template compare con il proprio nome e un `api_id` stabile. I template nuovi si possono richiamare con il nome o l’identificatore. OpenCode usa l’identificatore e visualizza il nome. Aggiorna il client alla RC15 per sincronizzare il catalogo dei template ogni 60 secondi. I prompt non sono inviati nel catalogo.

**Server → Gestione modelli** consente di rilevare, completare e installare i sette modelli del catalogo. Con un modello caricato puoi consultare l’elenco. Prima di installare occorre scaricarlo dalla memoria.

Questa versione locale non è firmata. Verifica gli ZIP con SHA256SUMS.txt prima di installare.

## Aggiornare il server alla RC15

1. Attendi la fine delle richieste prima di aggiornare il server GPU.
2. Sul server seleziona **Server → Ferma server**. Estrai lo ZIP Windows, esegui `Install.cmd`, scegli **1** e poi **0** per riutilizzare i modelli già pronti. Se la RC15 è già installata su disco, basta chiudere e riaprire Gufo.
3. Per mantenere l’abbinamento esistente, usa lo stesso indirizzo IPv4 del server e premi Invio quando viene proposta la rotazione delle credenziali. Il secondo indirizzo è quello del client. Riavvia il launcher se non si apre automaticamente.
4. Aggiorna il client come indicato sotto. Ricarica la dashboard del server dopo il riavvio.

## Aggiornare un client già abbinato

1. Sul PC client estrai il pacchetto aggiornato. Il servizio locale si arresta e riavvia automaticamente.
2. Estrai lo ZIP **Client-x64** e avvia **Install.cmd**. Anche l’opzione **2** dello ZIP completo installa lo stesso client. L’aggiornamento riutilizza l’abbinamento e l’elenco dei progetti. Per tutte le funzioni aggiorna entrambi i PC alla RC15.
3. Riapri OpenCode e avvia `%LOCALAPPDATA%\Gufo Client\Verifica.cmd`. Il rapporto `Verifica-contesto.txt` confronta il valore precedente, il limite sul server, il file aggiornato e il valore del servizio locale OpenCode. Se la CLI non è disponibile, l’ultima colonna indica “non disponibile”. Un progetto può avere impostazioni specifiche.

Il client verifica via HTTPS i limiti di contesto, input e output all’avvio e ogni 60 secondi mentre è attivo. Sincronizza i template Gufo e le varianti di ragionamento e salva una copia della configurazione prima di modificarla. Se il server non risponde mantiene i valori locali e riprova. Quando rileva una differenza chiede alla CLI di OpenCode di ricaricare il profilo. La correzione è inclusa, senza bisogno di Aggiorna.cmd.

## Ricerca NPU remota

Il client include le sottocartelle autorizzate e rispetta `.gitignore` e le esclusioni. Se la ricerca è attiva, OpenCode deve completare una chiamata esplicita a `gufo_search_project` prima di leggere o esplorare il progetto nel turno corrente. La cache e il prefetch non la sostituiscono. Il client riprova dopo un errore temporaneo e può confrontare direttamente i vettori se FAISS è indisponibile. Un indice verificato senza documenti restituisce zero risultati dopo la chiamata NPU. Se la verifica fallisce, controlla il servizio client e lo stato dell’indicizzazione.

In **Performance → Ricerca NPU → Chiamate NPU remote** trovi richieste esplicite, verifiche obbligatorie, prefetch, indicizzazione ed errori. I dati sono in memoria dal riavvio. La tabella mostra le ultime 32 richieste con ora, IP, tipo, numero di testi, durata ed esito. Non contiene codice o domande. I client precedenti possono apparire come non classificati. I risultati serviti dalla cache locale del client non generano una nuova richiesta HTTPS.

### Se il contatore resta a zero

Controlla che il progetto contenga file indicizzabili e che il client abbia terminato la prima scansione. Se vedi solo **Verifica obbligatoria**, il plugin ha fatto il controllo prima di uno strumento. **Strumento del modello** indica una richiesta esplicita. Un risultato dalla cache del client non incrementa questi contatori. Esporta i dati dalla pagina Performance per conservare le misure prima del riavvio.

## Installazione su due PC

1. **Server** — installa i driver AMD per GPU e NPU. Estrai lo ZIP completo in una cartella breve, chiudi Gufo e avvia Install.cmd. Scegli 1, indica il modello da usare oppure 0 per rilevare i modelli locali. Inserisci l’IPv4 privato del server. Lascia vuoto per il solo uso locale.
2. **Rete privata** — inserisci l’IPv4 del client per creare una regola firewall Windows limitata al secondo PC e alla porta TCP 18443. Richiede conferma UAC. Se preferisci gestire la regola manualmente premi Invio. Non inoltrare la porta sul router. Avvia Gufo e attendi che modello e ricerca NPU siano disponibili.
3. **Abbinamento** — trasferisci in modo riservato solo il file %LOCALAPPDATA%\Gufo Suite\Gufo-pair.json al client. Contiene una credenziale privata e il certificato pubblico del server. Mantieni lan.key sul server. Elimina le copie di trasferimento dopo la configurazione.
4. **Client** — chiudi OpenCode Desktop v2. Estrai lo ZIP Client e avvia Install.cmd, oppure scegli 2 nello ZIP completo. Al primo abbinamento indica il percorso di Gufo-pair.json. Riapri OpenCode, seleziona il provider Gufo EVO-X3 Hybrid e il modello. Il client non richiede GPU AMD, pesi locali o SSH.
5. **Verifica** — apri una cartella autorizzata o una sua sottocartella e chiedi a OpenCode di cercare una funzione con gufo_search_project. La prima scansione può richiedere tempo. La cartella corrente viene riconosciuta automaticamente.

### Come fermare Gufo

**Server → Ferma server** chiude il modello, la ricerca NPU, il launcher e il servizio HTTPS. Il riavvio automatico da OpenCode rimane sospeso fino alla riapertura manuale di Gufo. Per cambiare modello usa **Ferma modello**. Chiudere la scheda del browser lascia attivo il servizio.

### Dove trovo Gufo-pair.json?

Con il solo uso locale il file non viene creato. Chiudi il launcher con **Server → Ferma server**, esegui `%LOCALAPPDATA%\Gufo Suite\Server.cmd` e inserisci l’IPv4 privato del server. Per la regola firewall indica l’IPv4 del secondo PC. Riavvia Gufo e trasferisci in modo riservato il solo `Gufo-pair.json` dalla cartella di installazione. Se usi lo stesso IP puoi conservare l’abbinamento premendo Invio alla domanda sulla rotazione. Un nuovo abbinamento invalida la credenziale precedente. Se compare 10049, verifica di aver scelto un IP attivo del server e non quello del client. La dashboard LAN è separata.

### Modelli già presenti in LM Studio

Gufo controlla prima la libreria locale e poi rileva anche i file disponibili in `%USERPROFILE%\.lmstudio\models`. Per una libreria personalizzata imposta `GUFO_LM_MODELS` sul percorso della cartella prima di avviare installer e launcher. Il primo controllo SHA-256 può richiedere diversi minuti. Con **0** rilevi i modelli già pronti. Seleziona un modello per preparare eventuali conversioni e scaricare i soli componenti mancanti. Eliminare o spostare un file in LM Studio può renderlo indisponibile in Gufo. Dopo uno spostamento aggiorna il percorso e ripeti la scansione.

## Project lifecycle

The pinned status strip follows the running engine and its launch template. Use RC15 on both PCs. The client polls the OpenCode project list including archived entries every minute. Two consecutive successful snapshots without a previously matched ID trigger scoped deletion. Offline requests survive a restart. Closing or archiving a project does not trigger deletion. Use Elimina-dati-remoti.cmd for explicit removal. Server-managed project indexes and tagged activity expire after more than 14 days without queries. Older untagged shared engine checkpoints are excluded. Remote project source files and indexes stay on the client.

## Server menu

Manage models shows local disk use, source, supported features, templates and the latest measured benchmark. Pause and resume apply to network transfers. Removal requires confirmation and only targets verified, exclusive Gufo files. Server settings controls shared options independently of templates. Use LAN settings for local pairing and Updates to check release and file revisions without installing them automatically.

## Setup and operation

Extract the entire archive before installing. Choose one role per PC. Both use a local endpoint at 127.0.0.1:18090. The full installer includes Python, AMD runtime libraries, GUI, search dependencies and test bench. The smaller Client ZIP omits the native engine, GPU runtime, server TLS package and test bench.

- **Server → Stop server** closes the model, NPU search, launcher and HTTPS listener. Automatic startup stays paused until you explicitly reopen Gufo. To switch models while keeping the launcher running choose **Stop model**.
- **Server** — run Install.cmd, choose 1, select a model or skip, then enter the server’s private IPv4. Enter the client IP to request a private-profile firewall rule or configure TCP 18443 manually. The launcher owns the HTTPS listener. Keep it running. Choosing no IP allows local use. For unattended local-only setup on a new PC use Install.cmd --mode server --model tbrill.
- **Client** — close OpenCode, run the Client installer, supply the transferred pairing file, then open OpenCode. Selecting Gufo enables indexing of the active local workspace automatically, including eligible subdirectories. Use the Gufo Client shortcut to start the local bridge. Stop-Client.cmd stops it. Client.cmd lets you pair again and refresh model metadata. Existing independent OpenCode providers are preserved. Avoid running two Gufo bridges on one PC.
- **Client upgrades** — Run Install.cmd from the Client ZIP or choose Client in the full installer. The installer waits for idle, stops and restarts the local bridge and preserves pairing and existing folder approvals. RC15 checks context, input and output limits on startup and every 60 seconds over the paired connection. It backs up changed profiles, requests an OpenCode reload when available and retries offline. Run Verifica.cmd to refresh and inspect Verifica-contesto.txt. Update both PCs to RC15 for all features.
- **Privacy** — the client sends chat content, images, search queries and eligible source excerpts with relative file names over HTTPS. Indexing can start when an authorized workspace opens. Local exclusions include .gitignore, hidden paths, linked files and common secret patterns. These filters cannot detect every secret. Only authorize projects you can share with the server. Removing permission stops new indexing after restart. The local index cache remains under the client’s cache/projects folder.
- **Pairing** — the client trusts the supplied server certificate and uses a separate bearer credential. The LAN routes are limited to chat completions, model metadata and embeddings. File access, project leases, admin commands and the dashboard stay local. Keep both configuration folders private. Close the launcher and run Server.cmd to regenerate pairing credentials, change the server IP or disable sharing. Keep the current pairing when prompted to change only the firewall rule. Reopen Gufo and repeat client setup after rotation, an IP change or certificate expiry (one year). Remove the firewall rule Gufo-EVO-X3-HTTPS-18443 when no longer needed.
- **Search** — Each template has a separate NPU project search switch. When enabled the remote model must explicitly call `gufo_search_project` before exploration. The 15-minute chart counts successful remote query embeddings separately from indexing. The local index determines matches.
- **Reasoning** — OpenCode Desktop v2 supports Default (Template), Auto, Minimal, Low, Medium, High, XHigh and Max on reasoning-enabled templates. The underlying model may group levels. Default inherits the template, while Auto follows the model family.
- **Loop detection** — The gateway suggests bounded verification scripts and compares both actions and results. Different outcomes trigger a progress review. Four identical cycles suspend tools for one answer.
- **Local coding** — install OpenCode Desktop v2 with its CLI for coding runs. Node.js and project dependencies are required for React previews. The performance view holds recent gateway output in RAM. Treat generated code, logs, pairing files and rollback folders as private.


## Tested profiles

| Menu | Model | Identifier | Download¹ | Input | Draft |
| --- | --- | --- | ---: | --- | --- |
| 1 | Qwen4 35B TBrill 2.0 200x Q6_K | tbrill | 44.8 GB | Text + image | DFlash2 |
| 2 | Qwen4 35B Standard Q6_K | standard | 52.5 GB | Text + image | DFlash2 |
| 3 | Qwen4 35B Uncensored AD Q6_K | uncensored | 55.3 GB | Text + image | DFlash2 |
| 4 | Qwen3.8 27B Turbo Fable Q6_K | turbo | 25.9 GB | Text + image | — |
| 5 | Qwen4 35B Deckard Q4_K_M | deckard | 36.3 GB | Text | DFlash2 |
| 6 | Qwen3 Coder 42B Total Recall Q5_K_S | recall | 29.2 GB | Text | — |
| 7 | Inkling 2 Mini Q8_0 | inkling | 28.8 GB | Text + image | DFlash2 |

¹ Maximum download in decimal GB for a fresh library, including the matching projector and draft where applicable. **Allow 175 GB free for Standard or Uncensored**. Both can reuse a verified Multilingual Fix source for conversion. Otherwise the installer builds it from pinned inputs and an adapter. Newly downloaded base weights and adapter files used only to build the conversion are discarded after verification. Existing local inputs are preserved. TBrill requires both shards. Weights are downloaded separately and remain subject to each publisher’s terms.

RC15 prefers verified files under Gufo’s own models folder. Automatic LM Studio detection and the memory check are retained. External files can still be used in place. Set `GUFO_LM_MODELS` for a custom scan location. Removing an external file affects any template still referencing it.

To move verified catalog assets on the same volume, close Gufo, unload the relevant models, run `Models.cmd` and choose **M**. Review the paths and type **MOVE** to transfer the originals. No weights are copied or hard-linked. Models, drafts and projectors are verified independently. Keep both TBrill shards together. Required conversions are kept separately.

Five profiles default to **Prefill + Vision** when the matching projector passes verification. The final image projection can run on the NPU. Deckard has no verified projector in this catalog. Total Recall is text only. Reload the model after changing NPU settings.


## Search assets and maintenance

The first server launch checks the Hugging Face cache and downloads missing EmbeddingGemma 2 files (up to 1.53 GB). Obtain model access from the publisher if required, set HF_TOKEN for the launcher and retry from Models. Keep the token private. Use Models.cmd in the installed server folder to add models or resume interrupted downloads. Reinstalling a managed copy retains a rollback folder. Back up your work before updating. An older installation outside Gufo Suite must be closed before launching this build.

## Source and credits

Based on [Gufo](https://github.com/gufo-org/gufo). See LICENSE, NOTICE, THIRD_PARTY_NOTICES.md and the bundled GUI and dependency licenses. The engine sources are at the repository root. The Windows application and tests are under examples/evo3/suite. To package this revision use Python 3.12+ and examples/evo3/release_lan.py with --rc2 pointing to the verified RC2 Windows ZIP, --wheels pointing to the three pinned Windows wheels listed in WHEELS, --build pointing to a new directory outside the checkout and --out pointing to the output directory. RC2 supplies the unchanged native engine, embedded interpreter and runtime libraries. Model weights and the compiler toolchain are separate.
