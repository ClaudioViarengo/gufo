import {locale} from "./i18n.js";

// Use stable control IDs, never the translated label or a user's field value.
const help = new Map([
  ["loop_transformer", "Ripete da 1 a 3 strati ricorrenti centrali di Qwen4 35B. Adaptive sceglie 3 fino a 32.768 posizioni, 2 fino a 500.000 e 1 oltre. La profondità resta fissa per la sessione. Richiede una sola sessione, senza LoRA o MTP. Può rallentare la risposta o peggiorarne la qualità.", "Repeat 1–3 middle recurrent layers of Qwen4 35B. Adaptive selects 3 up to 32,768 positions, 2 up to 500,000 and 1 above. Depth stays fixed during a session. Requires one session without LoRA or MTP. May slow or degrade answers."],
  ["answer_quality", "Standard riserva spazio alla risposta. Accurata guida la lettura delle fonti. Massima controlla prima di mostrare la risposta, con un massimo di tre generazioni. In streaming solo Massima può riprovare.", "Standard reserves answer space. Accurate guides source reading. Maximum checks before displaying the answer, using up to three generations. Only Maximum can retry during streaming."],
  ["policy-script_hint", "Quando il client offre una shell, suggerisce verifiche con durata e numero di tentativi limitati. Non esegue lo script.", "When a shell is available, suggest bounded checks. No script is run by this switch."],
  ["policy-repeat_hint", "Dopo due cicli suggerisce una verifica unica. Se i risultati cambiano, l’avviso lascia disponibili le operazioni.", "After two cycles, suggest one consolidated check. Different outcomes leave tools available."],
  ["policy-review_hint", "Dal terzo ciclo chiede di valutare i progressi e provare una spiegazione diversa.", "From the third cycle, request a progress assessment and an alternative explanation."],
  ["policy-tool_stop", "Al raggiungimento della soglia richiede una risposta conclusiva senza altri strumenti per quel turno.", "At the threshold, request one closing answer with no further tool calls for that turn."],
  ["policy-tool_cycles", "Conta solo cicli consecutivi con le stesse operazioni e gli stessi risultati. Da 4 a 12.", "Count consecutive cycles with the same actions and results. Range 4 to 12."],
  ["policy-release_lm", "All’avvio tramite API attende che LM Studio sia libero e scarica i modelli locali dalla memoria. I file restano sul disco.", "On API startup, wait for LM Studio to be idle and unload its local models from memory. Files stay on disk."],
  ["policy-text_loop", "Verifica se la risposta visibile ripete lo stesso blocco di parole durante la generazione.", "Check generated answers for repeated blocks of words."],
  ["policy-reasoning_loop", "Controlla le ripetizioni durante il ragionamento separatamente dalla risposta visibile.", "Check reasoning for repetition separately from visible output."],
  ["policy-stream_cycles", "Numero di ripetizioni testuali necessarie per riconoscere un ciclo. Da 3 a 8.", "Number of repeated text blocks required for detection. Range 3 to 8."],
  ["policy-near_match", "Tollera circa una parola diversa ogni dodici nel testo ripetuto. I risultati degli strumenti restano confrontati separatamente.", "Allow about one changed word per twelve repeated words. Tool results are compared separately."],
  ["policy-recover", "Per richieste compatibili riprova dopo un ciclo senza ripetere operazioni esterne. Se spento, il rilevamento resta indipendente.", "Retry compatible requests after a loop without repeating external actions. Detection is independent."],
  ["policy-attempts", "Numero massimo di rigenerazioni interne dopo una ripetizione. Da 1 a 3.", "Maximum internal retries after repetition. Range 1 to 3."],
  ["policy-retry_prefix", "Riparte dal testo utile prima della ripetizione. Se spento, prepara la nuova risposta dalla richiesta originale.", "Continue from useful text preceding the loop. Otherwise rebuild from the original request."],
  ["policy-retry_tuning", "Applica solo durante il recupero le sostituzioni di campionamento selezionate.", "Use the selected sampling overrides only on recovery attempts."],
  ["policy-tune_temperature", "Usa temperatura 0,85 per variare la scelta dei token durante il recupero.", "Use temperature 0.85 to vary token selection during retries."],
  ["policy-tune_min_p", "Durante il recupero esclude i token sotto il 3% della probabilità massima.", "Exclude tokens below 3% of the highest probability on retries."],
  ["policy-tune_repeat_penalty", "Imposta a 1,15 la penalità per i token già usati durante il recupero.", "Use a repetition penalty of 1.15 on retries."],
  ["policy-tune_repeat_last_n", "Considera gli ultimi 2.048 token per la penalità durante il recupero.", "Consider the last 2,048 tokens for repetition penalties on retries."],
  ["policy-retry_output", "Limite superiore della risposta di recupero. Prevale un eventuale limite inferiore del client.", "Upper bound for a recovery answer. A lower client cap still applies."],
  ["policy-retry_reasoning", "Riduce il budget della risposta di recupero. Zero disattiva il ragionamento per questo passaggio.", "Cap reasoning on recovery. Zero turns reasoning off for this step."],
  ["policy-write_guard", "Interrompe una chiamata write incompleta se continua a ripetere blocchi. La protezione temporanea del registro API può attivarla anche separatamente.", "Stop an unfinished write that repeats blocks. The API log can also enable this temporarily."],
  ["policy-preview_write", "Mostra gli argomenti delle scritture nella dashboard locale. Può includere frammenti di file privati.", "Show write arguments on the local dashboard. They may include private file excerpts."],
  ["policy-halve", "Abilita la prima riduzione automatica del budget. Dipende da Budget adattivo.", "Enable the first automatic reduction. Requires Adaptive budget."],
  ["policy-quarter", "Abilita il secondo livello di riduzione. Se spento, rimane al massimo il dimezzamento selezionato.", "Enable the second reduction level. Otherwise only the selected half reduction can apply."],
  ["policy-summary_cap", "Applica un tetto dedicato quando OpenCode riassume la conversazione con budget adattivo.", "Apply a dedicated cap when OpenCode compacts the conversation with adaptive budgeting."],
  ["policy-summary_tokens", "Token di ragionamento massimi per il riassunto. Non aumenta un budget già inferiore.", "Maximum reasoning tokens for compaction. A smaller budget is preserved."],
  ["policy-clean_context", "Rimuove il ragionamento dei turni con strumenti solo dalla copia inoltrata, se la conservazione è disattivata.", "Remove prior tool-turn reasoning only from the forwarded copy when reasoning retention is off."],
  ["policy-targeted", "Invita a leggere porzioni di codice mirate invece di ricominciare l’esplorazione dopo un riassunto.", "Suggest focused code reads instead of restarting exploration after a summary."],
  ["policy-page_reads", "Applica limiti automatici quando il modello non specifica il numero di righe da leggere.", "Supply automatic limits when the model omits the number of lines."],
  ["policy-page_lines", "Limite predefinito per le letture senza intervallo. Può intervenire anche la ricerca NPU.", "Default size for unbounded reads. NPU search can also supply a range."],
  ["policy-focus_lines", "Riduce il numero di righe lette nei casi di esplorazione ripetitiva più intensa.", "Limit read length during frequent repeated exploration."],
  ["policy-dedup", "Riassume le letture identiche ancora presenti nella richiesta, preservando il contenuto modificato.", "Collapse identical reads already in the request while keeping changed content."],
  ["policy-restore_request", "Se manca, reinserisce la richiesta originale nella copia del turno inviata dopo la compattazione.", "Restore the original request if it is missing from the outgoing compacted turn."],
  ["policy-handoff", "Invita il modello a mantenere vincoli, decisioni già verificate e prossimo passo nel riassunto.", "Ask the model to retain constraints, verified decisions and next action in summaries."],
  ["policy-pause_reads", "Dopo numerose riletture, nasconde read e glob per un passaggio dell’agente build.", "After repeated reads, hide read and glob for one build-agent step."],
  ["policy-pause_search", "Nelle pause alternate per modifiche al codice, sospende anche le ricerche e i comandi. Richiede la pausa delle letture.", "On alternate editing pauses, suspend searches and commands too. Requires read pauses."],
  ["policy-check_once", "Quando riconosce una verifica già eseguita, suggerisce di riusarne il risultato.", "When a previous validation is detected, suggest reusing its result."],
  ["policy-progress_hint", "Invita a distinguere fra nuove evidenze e indagini già completate.", "Prompt the model to distinguish new evidence from completed checks."],
  ["policy-npu_required", "Richiede una ricerca esplicita sul client prima degli strumenti di progetto. Se spento lo strumento resta facoltativo quando disponibile.", "Require an explicit client lookup before using project tools. Otherwise search is optional when available."],
  ["policy-npu_rules", "Aggiunge al prompt di OpenCode le istruzioni per la ricerca obbligatoria. La verifica della ricerca è separata.", "Add mandatory search instructions to the OpenCode prompt. Search enforcement is separate."],
  ["policy-npu_pages", "Suggerisce alle letture locali gli intervalli dei risultati pertinenti della ricerca.", "Set local read ranges from relevant project search matches."],
  ["policy-npu_prefetch", "Allega estratti pertinenti alla richiesta quando la ricerca automatica è disponibile.", "Attach matching snippets to the request when automatic retrieval is available."],
  ["policy-inspect_prompt", "Permette la visualizzazione locale delle istruzioni per le nuove chiamate. Il contenuto può essere riservato. Non è incluso nel registro API condiviso.", "Enable local inspection of new calls. Instructions may be sensitive and stay out of the shared API log."],
  ["instruction-call", "Seleziona la richiesta del template da esaminare, poi premi Mostra istruzioni.", "Select the template request to inspect, then choose Show instructions."],
  ["language-select", "Cambia la lingua della dashboard e degli aiuti in questo browser.", "Change the language of this dashboard and its help in this browser."],
  ["theme-toggle", "Passa dal tema chiaro a quello scuro e viceversa.", "Switch between the light and dark themes."],
  ["model-select", "Scegli il modello di base. La lista dei template mostra le configurazioni disponibili per quel modello.", "Choose the base model. The template list shows configurations available for that model."],
  ["preset-select", "Carica i parametri e i prompt salvati nel template. Le impostazioni di avvio si applicano quando avvii il modello.", "Load the saved parameters and prompts. Launch settings take effect when you start the model."],
  ["preset-name", "Assegna un nome riconoscibile al template per distinguerlo dagli altri profili dello stesso modello.", "Give this template a name that distinguishes it from other profiles for the same model."],
  ["import-file", "Seleziona un file JSON con le impostazioni del template da importare.", "Choose a JSON file containing the template settings to import."],
  ["prompt-enabled", "Aggiunge alle richieste le istruzioni di sistema di questo template. Puoi disattivarle senza cancellare il testo.", "Add this template’s system instructions to requests. Turn them off without deleting the text."],
  ["prompt-body", "Descrivi ruolo, regole e formato delle risposte. GUFO aggiunge queste istruzioni a quelle del client. Massimo 8.000 caratteri.", "Describe the role, rules and response format. GUFO adds these instructions to those from the client. Limit 8,000 characters."],
  ["negative-enabled", "Applica a questo template le indicazioni sui comportamenti da evitare. Il testo resta salvato anche se le disattivi.", "Apply this template’s instructions about behaviors to avoid. Turning them off keeps the saved text."],
  ["negative-body", "Indica cosa evitare, per esempio ripetere una verifica con gli stessi dati. Sono istruzioni al modello, senza garanzia di blocco. Massimo 8.000 caratteri.", "Describe what to avoid, such as repeating a check on unchanged data. These instructions guide the model but cannot enforce a block. Limit 8,000 characters."],
  ["template-npu-search", "Richiede la ricerca del codice con gufo_search_project per questo template. La scelta è indipendente dal dispositivo che genera le risposte.", "Require project search with gufo_search_project for this template. This is independent of the device generating the response."],
  ["x3-mode", "Scegli quali calcoli affidare alla NPU. Prefill elabora il testo in ingresso, Vision usa la NPU per la proiezione finale delle immagini. Le opzioni dipendono dal modello.", "Choose which work goes to the NPU. Prefill processes input text and Vision uses the NPU for the final image projection. Available modes depend on the model."],
  ["speculative", "Un modello o modulo ausiliario propone token che il modello principale verifica. Può accelerare la generazione se molte proposte vengono accettate.", "A draft model or module proposes tokens for the main model to verify. Generation can be faster when many proposals are accepted."],
  ["context", "Numero massimo di token condiviso da istruzioni, cronologia, risultati degli strumenti e risposta. Finestre più ampie richiedono più memoria. 0 usa il valore del modello.", "Maximum tokens shared by instructions, conversation, tool results and output. Larger windows need more memory. Use 0 for the model default."],
  ["max_tokens", "Limita i token generati per risposta. −1 rimuove questo limite. Restano validi lo spazio nel contesto e gli eventuali limiti del client.", "Limit generated tokens per response. −1 removes this cap. The available context and any client limits still apply."],
  ["think", "Attiva o disattiva il ragionamento del modello prima della risposta. Auto segue la configurazione disponibile per il modello.", "Enable or disable reasoning before the answer. Auto follows the available model configuration."],
  ["reasoning_effort", "Imposta il livello di ragionamento predefinito. Livelli più alti possono aumentare tempi e consumo di token. Il client può richiedere un livello diverso.", "Set the default reasoning effort. Higher levels may increase latency and token use. Clients can request a different level."],
  ["reasoning_budget", "Fissa quanti token destinare al ragionamento. 0 lo disattiva, −1 rimuove il limite dedicato. Il budget adattivo può ridurre un valore positivo.", "Cap tokens spent reasoning. 0 disables reasoning and −1 removes the dedicated cap. Adaptive budgeting can reduce a positive limit."],
  ["preserve_thinking", "Conserva il ragionamento precedente nella cronologia inviata al modello. Con On, per Qwen4 35B in OpenCode il gateway può reinserirlo dalla memoria della stessa sessione per ridurre il prefill. Occupa spazio nel contesto.", "Keep previous reasoning in the history sent to the model. With On, the Qwen4 35B gateway can restore it in the same OpenCode chat to reduce prefill. It consumes context space."],
  ["adaptive_reasoning", "Riduce il budget di ragionamento quando rileva verifiche ripetute o passaggi lunghi con strumenti. Richiede un budget positivo.", "Reduce the reasoning budget during repeated checks or long tool sequences. Requires a positive reasoning budget."],
  ["temperature", "Regola la casualità della scelta dei token. Valori bassi favoriscono risposte più prevedibili, valori alti aumentano la varietà.", "Control randomness in token selection. Lower values favor predictable answers and higher values increase variety."],
  ["top_k", "Mantiene solo i K token più probabili a ogni passo. Riduci K per restringere le alternative. 0 disattiva il filtro.", "Keep only the K most likely tokens at each step. Lower K narrows the choices. 0 disables this filter."],
  ["top_p", "Mantiene i token più probabili fino a raggiungere la quota di probabilità indicata. Con 0,9 copre almeno il 90%. Con 1 non esclude alternative.", "Keep the most likely tokens until their combined probability reaches this threshold. 0.9 covers at least 90%. 1 keeps all candidates."],
  ["min_p", "Esclude i token con probabilità inferiore a una frazione di quella del token più probabile. Con 0,05 la soglia è il 5% del massimo. 0 disattiva il filtro.", "Exclude tokens below a fraction of the highest token probability. With 0.05 the cutoff is 5% of the maximum. 0 disables this filter."],
  ["seed", "Inizializza il generatore casuale. Usa lo stesso numero per confrontare prove simili. −1 sceglie un seme casuale.", "Initialize the random generator. Use the same number to compare similar runs. −1 selects a random seed."],
  ["repeat_penalty", "Scoraggia il riuso dei token recenti. 1 è neutro. Valori troppo alti possono alterare nomi e codice che devono ripetersi.", "Discourage reuse of recent tokens. 1 is neutral. Excessive penalties can alter names and code that need to repeat."],
  ["repeat_last_n", "Numero di token recenti considerati per penalizzare le ripetizioni. Aumentalo per includere una parte più ampia della cronologia.", "Number of recent tokens checked for repetition. Increase it to consider a longer stretch of history."],
  ["frequency_penalty", "Con valori positivi penalizza un token in proporzione al numero di volte in cui è comparso. 0 è neutro.", "Positive values penalize a token in proportion to how often it has appeared. 0 is neutral."],
  ["presence_penalty", "Con valori positivi scoraggia un token già comparso, indipendentemente dal numero di occorrenze. 0 è neutro.", "Positive values discourage a token that has appeared at least once, regardless of frequency. 0 is neutral."],
  ["weight_offload", "Per i modelli Qwen4 35B Q6_K compatibili puoi inserire fino a 1000000 token nella finestra di contesto. Una sessione, KV FP16 su GPU. Il motore sposta i pesi degli esperti al crescere del contesto. Capacità e velocità dipendono dalla memoria disponibile.", "For compatible Qwen4 35B Q6_K models, enter up to 1000000 tokens in Context window. One session, FP16 KV on GPU. Expert weights move as the context grows. Available memory limits capacity and speed."],
  ["kv_offload", "Se la KV non entra interamente sulla GPU, mantiene almeno le prime 260.000 posizioni sulla GPU e usa la RAM per il resto. Per usarlo disattiva lo scarico dinamico dei pesi.", "If KV exceeds GPU capacity, keep at least the first 260,000 positions on the GPU and use RAM for the rest. Disable dynamic weight offloading to use this mode."],
  ["kv_ssd_emergency", "Quando la RAM non basta, permette di salvare su SSD al massimo le ultime 8.192 posizioni della KV. Le letture da disco possono rallentare la generazione.", "When RAM runs short, allow at most the last 8,192 KV positions on SSD. Disk reads may slow generation."],
  ["kv_q8", "Comprime la memoria di attenzione da FP16 a Q8 senza modificare i pesi del modello. Riduce lo spazio richiesto, con possibili variazioni di precisione e velocità.", "Compress the attention cache from FP16 to Q8 without changing model weights. This saves space and may affect precision and speed."],
  ["dynamic_memory", "Recupera memoria dalle cache inattive quando lo spazio scarseggia e limita la cache RAM automatica a 4 GiB. La riserva si imposta qui sotto.", "Reclaim idle cache under memory pressure and cap automatic RAM caching at 4 GiB. Set the reserve below."],
  ["memory_reserve_gib", "Memoria che la gestione della cache cerca di lasciare libera per Windows e le altre applicazioni. Aumentala se il PC diventa poco reattivo.", "Memory the cache manager aims to leave available for the operating system and other applications. Raise it if the PC becomes sluggish."],
  ["cache_ram_gib", "Spazio RAM per salvare stati e riprendere richieste con un prefisso comune. 0 usa il dimensionamento automatico.", "RAM for saved states that let requests resume from a shared prefix. 0 chooses the size automatically."],
  ["sessions", "Numero di sessioni che possono mantenere uno stato simultaneamente. Più sessioni richiedono più memoria. Le modalità di gestione KV e pesi richiedono una sola sessione.", "Number of sessions that can hold state simultaneously. More sessions require more memory. Managed KV and weight modes require one session."],
  ["cache_ram_off", "Disattiva i salvataggi della cache di continuazione in RAM. La conversazione attiva può ancora riutilizzare il prefisso già elaborato.", "Disable continuation checkpoints in RAM. The active conversation may still reuse its processed prefix."],
  ["cache_disk", "Salva su disco gli stati di continuazione per riprendere richieste compatibili. Può contenere dati della conversazione. Scegli una cartella privata.", "Save continuation states on disk to resume compatible requests. They may contain conversation data. Choose a private folder."],
  ["cache_disk_dir", "Cartella in cui GUFO conserva gli stati di continuazione su disco.", "Folder where GUFO stores continuation states on disk."],
  ["cache_disk_gib", "Spazio massimo su disco per gli stati di continuazione salvati, espresso in GiB.", "Maximum disk space in GiB for saved continuation states."],
  ["cache_disk_staging_gib", "Limita la RAM temporanea per trasferire gli stati di continuazione tra memoria e disco.", "Limit temporary RAM used to transfer continuation states between memory and disk."],
  ["model_family", "Identifica l’architettura del modello. Determina opzioni compatibili, valori predefiniti e moduli ausiliari disponibili.", "Identify the model architecture. This determines compatible options, defaults and support modules."],
  ["models_dir", "Cartella in cui cercare i modelli installati e i relativi file di supporto.", "Folder to search for installed models and their support files."],
  ["model", "File dei pesi del modello principale usato per generare e verificare le risposte.", "Main model weights used to generate and verify responses."],
  ["mtp_model", "File ausiliario per prevedere più token alla volta con MTP. Deve essere compatibile con il modello principale.", "Support file for multi-token prediction with MTP. It must match the main model."],
  ["dflash_model", "Modello leggero che propone blocchi di token quando selezioni DFlash2. Il modello principale verifica le proposte.", "Small model that proposes blocks of tokens when DFlash2 is selected. The main model verifies the proposals."],
  ["dspark_model", "Modello ausiliario compatibile da usare per la generazione speculativa con DSpark.", "Compatible support model for speculative decoding with DSpark."],
  ["mmproj", "Proiettore che trasforma le immagini in dati leggibili dal modello. Se il campo è vuoto, il motore cerca un file compatibile.", "Projector that converts images into model inputs. Leave empty to let the engine look for a compatible file."],
  ["executable", "Programma che GUFO avvia per eseguire il modello e servire le richieste API.", "Program GUFO starts to run the model and serve API requests."],
  ["served_model_name", "Identificatore del modello usato dai client nelle richieste API. Se lo cambi, verifica i collegamenti dei client.", "Model identifier used by clients in API requests. Check client configurations if you change it."],
  ["lora_init_without_apply", "Carica gli adattatori all’avvio senza applicarli subito. Potrai regolarne il peso durante l’esecuzione.", "Load adapters at startup without applying them immediately. Adjust their strength while the model runs."],
  ["adapter-kind", "Scegli come applicare l’adattatore, per esempio come LoRA o come vettore di controllo.", "Select how to apply the adapter, for example as a LoRA or a steering vector."],
  ["adapter-path", "File dell’adattatore da caricare insieme al modello di base. Verifica che le architetture siano compatibili.", "Adapter file to load with the base model. Check that the architectures are compatible."],
  ["adapter-scale", "Intensità dell’adattatore. 0 annulla il contributo, 1 applica il peso originale.", "Adapter strength. 0 removes its contribution and 1 applies the original weight."],
  ["tb-mode", "Scegli come attivare Turbo Brilliance. Auto usa il profilo Coder in OpenCode, Manuale richiede un tag esplicito, Disattivato ignora i tag.", "Choose how Turbo Brilliance activates. Auto uses the Coder profile in OpenCode, Manual requires an explicit tag and Disabled ignores tags."],
  ["evo-idle", "Secondi di inattività prima di liberare le risorse Vision. Un tempo breve recupera memoria prima ma può rallentare la prossima immagine.", "Idle seconds before releasing Vision resources. A shorter timeout frees memory sooner but may slow the next image."],
  ["host", "Indirizzo di rete su cui il motore accetta connessioni. 127.0.0.1 limita l’ascolto a questo computer.", "Network address on which the engine accepts connections. 127.0.0.1 limits access to this computer."],
  ["port", "Porta TCP su cui il motore riceve le richieste API. Deve essere libera e corrispondere alla configurazione del collegamento.", "TCP port on which the engine receives API requests. It must be free and match the connection settings."],
  ["x3-auto", "Avvia l’indicizzazione dei progetti quando li apri in OpenCode, così la ricerca può trovare il codice.", "Start indexing projects when you open them in OpenCode so project search can find code."],
  ["x3-prefetch", "Cerca automaticamente frammenti di codice pertinenti alla richiesta. L’obbligo di chiamare gufo_search_project si configura nel template.", "Automatically retrieve relevant code snippets for a request. The template controls whether gufo_search_project must be called explicitly."],
  ["x3-projects", "Scegli il progetto aperto in OpenCode di cui vuoi controllare l’indice ed eseguire ricerche.", "Select an open OpenCode project to inspect or search its index."],
  ["x3-folder", "Cartella principale del progetto in cui indicizzare e cercare i file delle sottocartelle incluse.", "Project root in which to index and search files in included subfolders."],
  ["x3-include", "Includi questa cartella nella ricerca del progetto. Disattiva per escluderla dall’indicizzazione.", "Include this folder in project search. Turn off to exclude it from indexing."],
  ["x3-query", "Scrivi un nome o una descrizione del codice da cercare nell’indice del progetto selezionato.", "Enter a name or describe the code to find in the selected project’s index."],
  ["pf-size", "Numero di token usati nella prova di riuso del prefisso. Il benchmark usa il modello in esecuzione e può sostituire la cache corrente.", "Token count for the shared-prefix test. The benchmark uses the running model and may replace its current cache."],
  ["pf-peak", "Dimensione massima prevista per i messaggi in ingresso. La regolazione automatica la usa per proporre impostazioni adeguate al carico.", "Expected peak input size. Automatic tuning uses it to suggest settings for the workload."],
  ["log-search", "Filtra il registro per percorso, modello o strumento. La ricerca riguarda le chiamate già registrate.", "Filter recorded API requests by path, model or tool."],
  ["log-filter", "Mostra tutte le chiamate, quelle in corso, quelle con strumenti oppure gli errori e gli annullamenti.", "Show all requests, active requests, tool calls, or errors and cancellations."],
  ["log-guard", "Interrompe le nuove risposte che ripetono operazioni di scrittura. La modifica resta valida fino al riavvio.", "Stop new responses with repetitive write operations. The setting lasts until restart."],
  ["setup-use-pkexec", "Usa la finestra di autenticazione del desktop Linux quando l’installazione richiede privilegi amministrativi.", "Use the Linux desktop authentication dialog when installation needs administrator privileges."],
  ["setup-gufo-repo", "Indirizzo del repository Git da cui scaricare i sorgenti del motore per la compilazione.", "Git repository from which to download engine source code for the build."],
  ["setup-gufo-branch", "Ramo Git del motore da compilare. Scegli un ramo compatibile con la versione di GUFO.", "Git branch to build. Choose a branch compatible with this GUFO version."],
  ["setup-gufo-path", "Cartella locale dei sorgenti del motore da compilare.", "Local folder containing the engine source code to build."],
  ["setup-jobs", "Numero di attività di compilazione simultanee. Riducilo se durante la compilazione manca RAM.", "Number of parallel build jobs. Lower it if the build runs out of RAM."],
  ["setup-rocm", "Percorso di installazione degli strumenti ROCm o TheRock per compilare il supporto alle GPU AMD.", "Installation path of the ROCm or TheRock tools used to build AMD GPU support."],
  ["setup-vcpkg", "Cartella di vcpkg, usata su Windows per trovare e installare le dipendenze di compilazione.", "Folder for vcpkg, used on Windows to locate and install build dependencies."],
  ["setup-ext-dir-input", "Cartella con i sorgenti di un’estensione da includere nella compilazione del motore.", "Folder containing extension source code to include in the engine build."],
  ["setup-log-select", "Scegli il registro di installazione o compilazione da leggere.", "Choose which installation or build log to read."],
  ["ext-source-input", "Indica l’origine dell’estensione da installare. Usa solo sorgenti di cui ti fidi.", "Specify the source of the extension to install. Use only sources you trust."],
  ["ext-replace-builtin", "Consente all’estensione scelta di sostituire quella integrata con lo stesso nome.", "Allow the selected extension to replace the built-in extension with the same name."],
  ["picker-path", "Inserisci il percorso della cartella da aprire nella finestra di selezione.", "Enter the folder path to open in the file picker."],
  ["picker-filter", "Restringe l’elenco ai nomi che contengono il testo digitato.", "Narrow the list to names containing the text you enter."],
  ["provider", "Parametro fornito dall’estensione. Se resta vuoto, GUFO non passa un valore personalizzato al motore.", "Extension setting. Leave it empty to omit a custom value from the engine command."],
  ["stat-kv", "Precisione della cache di attenzione in uso. FP16 conserva il formato a 16 bit, Q8 riduce la memoria usata dalla KV.", "Precision of the active attention cache. FP16 keeps 16-bit values and Q8 reduces the memory needed for KV."],
  ["stat-space", "Livelli MoE che condividono memoria sul totale del modello e GiB recuperati per il contesto. Con 0/40 tutti i livelli sono residenti.", "MoE layers sharing storage out of all model layers, and GiB reclaimed for context. At 0/40 all layers are resident."],
  ["stat-loaded", "Caricamenti di esperti dal GGUF e sostituzioni di esperti già presenti. Un esperto può essere caricato più volte. La cache di sistema può evitare una lettura fisica del disco.", "Expert loads from the GGUF and replacements of occupied slots. An expert may load more than once. The OS cache can avoid physical disk reads."],
  ["stat-hits", "Quante volte il router ha trovato un esperto già disponibile sulla GPU, evitando di caricarlo di nuovo.", "How many times a requested expert was already available on the GPU, avoiding another load."],
  ["stat-predicted", "Esperti precaricati che il router ha poi richiesto, sul totale dei precaricamenti. Un valore di 8/10 indica otto previsioni utilizzate su dieci.", "Prefetched experts later requested by the router out of all predictions. For example, 8/10 means eight of ten predictions were used."],
  ["stat-dma", "Trasferimenti di dati verso la GPU che possono sovrapporsi al calcolo. Un solo esperto può richiedere più copie.", "Data transfers to the GPU that can overlap computation. One expert may require several copies."],
  ["stat-gpu", "Posizioni KV allocate sulla GPU. La conversazione può averne usate meno. RAM e SSD compaiono quando il motore utilizza anche questi livelli.", "KV positions allocated on the GPU. The conversation may use fewer. RAM and SSD appear when the engine uses those tiers."],
  ["stat-reserve", "Riserva di RAM impostata per il modello in esecuzione. La memoria effettivamente libera varia con il carico del sistema.", "RAM reserve configured for the running model. Actual free memory varies with system load."]
].map(([key,it,en])=>[key,{it,en}]));

const selector = "input,select,textarea,#theme-toggle,[data-param-help]";
const entries = new Map();
const targets = new WeakMap();
let seq = 0, current, timer, pinned = false;

function keyFor(field) {
  if (field.dataset.providerOption) return "provider";
  if (field.dataset.adapterField) return "adapter-" + field.dataset.adapterField;
  if (field.hasAttribute("data-live-adapter-scale")) return "adapter-scale";
  if (field.matches(".log-guard input")) return "log-guard";
  if (field.matches(".log-search")) return "log-search";
  if (field.matches(".log-filter")) return "log-filter";
  return field.dataset.paramHelp || field.id;
}

function update(entry) {
  const {field, tip, marker, key} = entry;
  const label = field.labels?.[0] || (key === "prompt-body" ?
    document.querySelector("#template-prompt summary > span") : null);
  const provider = field.closest(".ext-option")?.querySelector(".hint")?.textContent;
  tip.textContent = (key === "provider" && provider) || help.get(key)[locale()];
  if (!label) return;
  // Translated labels have their text replaced during a language change.
  if (!label.contains(marker)) label.append(marker);
  targets.set(label,entry);
  marker.setAttribute("aria-label", (locale()==="it" ? "Aiuto per " : "Help for ") + label.textContent.trim());
}

function attach(field) {
  const key = keyFor(field);
  if (!help.has(key) || entries.has(field)) return;
  const tip = document.createElement("div");
  tip.className = "parameter-tip";
  tip.id = "gufo-help-" + (++seq);
  tip.setAttribute("role","tooltip");
  tip.hidden = true;
  if (tip.showPopover) tip.popover = "manual";
  (field.closest("dialog") || document.body).append(tip);
  const marker = document.createElement("span");
  marker.className = "parameter-info";
  marker.tabIndex = 0;
  marker.setAttribute("role","button");
  marker.setAttribute("aria-describedby",tip.id);
  const entry = {field,tip,marker,key};
  entries.set(field,entry);
  for (const element of [field,marker,tip]) targets.set(element,entry);
  const prior = field.getAttribute("aria-describedby");
  field.setAttribute("aria-describedby",[prior,tip.id].filter(Boolean).join(" "));
  update(entry);
  if (field.dataset.paramHelp) field.addEventListener("click",()=>openTip(entry,field,true));
  marker.addEventListener("click",event=>{
    event.preventDefault();
    event.stopPropagation();
    if (pinned && current===entry) closeTip();
    else openTip(entry,marker,true);
  });
  marker.addEventListener("keydown",event=>{
    if (event.key==="Enter" || event.key===" ") {
      event.preventDefault();
      event.stopPropagation();
      marker.click();
    }
  });
}

function closeTip() {
  clearTimeout(timer);
  if (current) {
    const {tip} = current;
    if (tip.hidePopover && tip.matches(":popover-open")) tip.hidePopover();
    tip.hidden = true;
  }
  current = null;
  pinned = false;
}

function openTip(entry,anchor,lock=false) {
  closeTip();
  if (!anchor?.isConnected || !anchor.getClientRects().length) return;
  current = entry;
  pinned = lock;
  const {tip} = entry;
  tip.hidden = false;
  if (tip.showPopover) tip.showPopover();
  const r = anchor.getBoundingClientRect();
  const fieldRect = entry.field.getBoundingClientRect();
  const w = document.documentElement.clientWidth;
  const h = window.innerHeight;
  const left = Math.max(10, Math.min(w-tip.offsetWidth-10, r.left+r.width/2-tip.offsetWidth/2));
  const below = Math.max(r.bottom,fieldRect.bottom)+9;
  const above = Math.min(r.top,fieldRect.height ? fieldRect.top : r.top)-tip.offsetHeight-9;
  const top = above>=10 ? above : below+tip.offsetHeight<=h-10 ? below : r.top-tip.offsetHeight-9;
  tip.style.left = Math.round(left)+"px";
  tip.style.top = Math.round(Math.max(10, Math.min(h-tip.offsetHeight-10,top)))+"px";
}

function find(target) {
  for (let node=target; node; node=node.parentElement) {
    if (targets.has(node)) return targets.get(node);
  }
}

document.addEventListener("pointerover",event=>{
  if (event.pointerType==="touch" || pinned) return;
  const entry = find(event.target);
  if (!entry) return;
  clearTimeout(timer);
  if (current===entry) return;
  timer = setTimeout(()=>{
    if (event.target.matches(":hover")) openTip(entry,event.target);
  },300);
});
document.addEventListener("pointerout",event=>{
  if (pinned || event.pointerType==="touch" || !find(event.target)) return;
  clearTimeout(timer);
  if (current && current!==find(event.relatedTarget)) timer=setTimeout(closeTip,160);
});
document.addEventListener("focusin",event=>{
  const entry=find(event.target);
  if (!entry) return closeTip();
  if (event.target===entry.marker || event.target.matches(":focus-visible")) openTip(entry,event.target);
});
document.addEventListener("focusout",event=>{
  if (find(event.target) && find(event.target)!==find(event.relatedTarget)) closeTip();
});
document.addEventListener("pointerdown",event=>{
  if (event.target.closest(".parameter-info,.parameter-tip")) return;
  closeTip();
},true);
document.addEventListener("keydown",event=>{
  if (event.key==="Escape" && current) {
    event.preventDefault();
    event.stopPropagation();
    closeTip();
  }
},true);
document.addEventListener("input",closeTip,true);
document.addEventListener("scroll",event=>{
  if (current && event.target!==current.tip) closeTip();
},true);
window.addEventListener("resize",closeTip);
window.addEventListener("blur",closeTip);
window.addEventListener("gufo-language-change",()=>{
  closeTip();
  entries.forEach(update);
});

document.querySelectorAll(selector).forEach(attach);
// Adapters, API filters and provider settings can be built after startup.
new MutationObserver(records=>{
  for (const record of records) {
    for (const element of record.addedNodes) {
      if (element.nodeType!==1 || element.matches(".parameter-tip,.parameter-info")) continue;
      if (element.matches(selector)) attach(element);
      element.querySelectorAll(selector).forEach(attach);
    }
    for (const element of record.removedNodes) {
      if (element.nodeType!==1 || element.isConnected) continue;
      if (element.matches(".parameter-info")) {
        const entry=targets.get(element);
        if (entry?.field.isConnected) update(entry);
      }
      if (!element.matches(selector) && !element.querySelector(selector)) continue;
      for (const [field,entry] of entries) {
        if (field.isConnected) continue;
        if (entry===current) closeTip();
        entry.tip.remove();
        entry.marker.remove();
        entries.delete(field);
      }
    }
  }
}).observe(document.body,{subtree:true,childList:true});
