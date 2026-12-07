# Acceptance scenarios
Run in order. Clear processed.sqlite and deliveries.jsonl before the suite only, with both servers stopped. Restart middleware for configuration changes; restore normal configuration after each case. TX101 remains processed after case 1. Validate/authenticate/reconcile before duplicate lookup. Failed delivery must not mark TX105 processed. Check delivery count delta for every case.
01. Valid Pune: Use normal configuration. Expected HTTP 200; new deliveries 1.
02. Valid Chennai: Use normal configuration. Expected HTTP 200; new deliveries 1.
03. Duplicate TX101: Use normal configuration. Expected HTTP 200; new deliveries 0.
04. Failed transaction: Use normal configuration. Expected HTTP 200; new deliveries 0.
05. Missing city: Use normal configuration. Expected HTTP 400; new deliveries 0.
06. Malformed JSON: Use normal configuration. Expected HTTP 400; new deliveries 0.
07. Bad event key: Use normal configuration. Expected HTTP 401; new deliveries 0.
08. Unknown transaction: Use normal configuration. Expected HTTP 404; new deliveries 0.
09. Amount mismatch: Use normal configuration. Expected HTTP 409; new deliveries 0.
10. Unknown weather city: Use normal configuration. Expected HTTP 502; new deliveries 0.
11. Weather unauthorized: Set WEATHER_API_KEY to a different value in middleware only. Expected HTTP 502; new deliveries 0.
12. Weather unavailable: Set WEATHER_API_URL=http://127.0.0.1:8766/weather-error. Expected HTTP 502; new deliveries 0.
13. Weather timeout: Set WEATHER_API_URL=http://127.0.0.1:8766/weather-slow. Expected HTTP 504; new deliveries 0.
14. Invalid forecast response: Set WEATHER_API_URL=http://127.0.0.1:8766/weather-invalid. Expected HTTP 502; new deliveries 0.
15. Receiver rejects: Set NOTIFICATION_URL=http://127.0.0.1:8766/notify-reject. Expected HTTP 502; new deliveries 0.
16. Receiver unavailable: Set NOTIFICATION_URL=http://127.0.0.1:8766/notify-error. Expected HTTP 502; new deliveries 0.
17. Receiver timeout: Set NOTIFICATION_URL=http://127.0.0.1:8766/notify-slow. Expected HTTP 504; new deliveries 0.