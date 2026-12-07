1. Restart middleware and resend TX101: no new delivery, HTTP 200.
2. Restore normal URLs and send TX105: HTTP 200, exactly one new delivery after prior failures.
3. Inspect all delivery records: exactly six approved fields, no secrets.
4. Inspect logs: no key values or raw sensitive data; failures logged with UTC time.
5. Query original transactions.sqlite: all five records unchanged; no transaction data overwritten.