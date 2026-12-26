# GUFO EVO-X3 · Coda delle attività

Implementate nella RC9. Verifiche eseguite su dati isolati.

- [x] **1. Dashboard — modello e template in esecuzione.** Mostrare in modo permanente e ben visibile il nome del modello e del template effettivamente in uso, anche per le richieste remote. Cambiare la selezione nel modulo deve lasciare invariata l’indicazione di esecuzione fino al cambio effettivo. Quando il motore è fermo, indicarlo esplicitamente.
- [x] **2. Eliminazione di un progetto da OpenCode Client.** Alla cancellazione del progetto, eliminare tutti i relativi dati presenti sul server. Distinguere la cancellazione dalla semplice chiusura del progetto. Verificare che l’operazione riguardi solo il progetto interessato e che venga completata anche se il server è temporaneamente offline.
- [x] **3. Pulizia automatica dopo due settimane.** Eliminare dal server tutti i dati di un progetto quando sono trascorsi più di 14 giorni dall’ultima interrogazione. Una nuova interrogazione fa ripartire il conteggio. Le operazioni automatiche di manutenzione non devono prolungare la conservazione. Verificare la soglia esatta dei 14 giorni e la protezione dei progetti ancora attivi.

## Verifiche per le attività 2 e 3

Censire i dati effettivamente conservati sul server e usare un identificatore che distingua progetti omonimi anche su client diversi. La pulizia riguarda i dati del progetto sul server. Preservare i sorgenti sul client, i modelli, i template condivisi e i dati degli altri progetti.
