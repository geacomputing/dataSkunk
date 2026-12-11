# Download CDS asincroni

Con l'ambiente `dataskunk` attivo e dalla directory del progetto:

```bash
python orchestrator/run_downloads.py
python orchestrator/async_downloads.py check --watch --interval 60
```

Il primo comando registra gli script e invia le richieste, poi Snakemake termina. Il secondo controlla CDS ogni 60 secondi e scarica i risultati pronti; fermarlo con Ctrl+C. Usare `check` senza `--watch` per un singolo controllo, adatto a uno scheduler. Il controllo deve essere eseguito per completare i download. Il database conserva stati e ID CDS tra un'esecuzione e l'altra.

Il limite `cds.max_active_requests` include le richieste in corso e gli invii dall'esito sconosciuto. La configurazione è stata impostata a 10 su richiesta, ma [ECMWF raccomanda invii sequenziali](https://forum.ecmwf.int/t/data-stores-service-protection-measures-affecting-data-downloads-and-account-access-cds-ads-ewds-ecds/15481); il parallelismo può comportare limitazioni dell'account. Il limite documentato per ERA5 single-levels è 120.000 campi per richiesta, soggetto a variazioni; non viene stimato il volume in byte. [Documentazione CDS](https://confluence.ecmwf.int/spaces/CKB/pages/174856258/Climate%2BData%2BStore%2BCDS%2Bdocumentation).

Le richieste con esito di invio sconosciuto non sono reinviate automaticamente. Il monitor riprova errori di connessione e timeout con backoff e un massimo configurabile. Errori terminali e retry esauriti richiedono un controllo manuale. Uno script modificato o un percorso di output condiviso sono bloccati per evitare collisioni.

```sql
SELECT name, state, request_id, attempts FROM downloads;
SELECT d.name, e.state, e.created_at, e.details FROM download_events e JOIN downloads d ON d.id=e.download_id ORDER BY d.name, e.created_at DESC, e.id DESC;
```
