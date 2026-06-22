# Noctua Monitoring (Prometheus + Loki + Grafana)

Schlüsselfertiger Stack, der Noctuas Metriken und Logs in Grafana sichtbar macht.

## Was wird visualisiert?

- **Metriken** (Prometheus, Exporter `noctua metrics-serve` auf Port 9777):
  Fenster-/Wochen-Füllgrad, Zeit bis Reset, Fenster aktiv, im Zeitfenster,
  Läufe gesamt/nach Ergebnis, kumulierte Kosten, letzter Lauf.
- **Logs** (Loki via Promtail): strukturierte Events (`events.jsonl`) und der
  menschliche Lauf-Log (`noctua.log`).

Dashboard „🦉 Noctua – Übersicht" wird automatisch provisioniert.

## Voraussetzung auf dem Host

Der Exporter läuft als User-Service (`noctua-metrics.service`). Damit die
Container ihn erreichen, muss er auf einer von Docker erreichbaren Adresse
lauschen. In der Noctua-`config.yaml`:

```yaml
metrics:
  host: "0.0.0.0"   # statt 127.0.0.1, damit host.docker.internal scrapen kann
  port: 9777
```

Danach `systemctl --user restart noctua-metrics.service`.

> ⚠️ Sicherheit: Mit `0.0.0.0` ist Port 9777 grundsätzlich von außen erreichbar.
> Auf dem Server per Firewall sperren, z. B. `sudo ufw deny 9777`. Die Metriken
> enthalten keine Geheimnisse, aber Verbrauchszahlen.

## Start

```bash
cd monitoring
cp .env.example .env        # NOCTUA_STATE_DIR + Grafana-Passwort setzen
docker compose up -d
```

- Grafana: `http://<server>:3000` (Login `admin` / `GF_ADMIN_PASSWORD`)
- Prometheus: nur lokal auf `127.0.0.1:9090`

### Hinter nginx unter grafana.bidiac.de (empfohlen)

Grafana ist im Compose bereits auf `127.0.0.1:3000` gebunden (nicht öffentlich).
Reihenfolge:

```bash
# 1) Stack starten (Grafana muss laufen, sonst 502)
cd ~/noctua/monitoring && cp .env.example .env   # GF_ADMIN_PASSWORD + GF_ROOT_URL setzen
docker compose up -d

# 2) nginx-vhost einspielen (braucht sudo – du als Owner)
sudo cp ~/noctua/monitoring/nginx/grafana.conf /etc/nginx/sites-available/grafana.conf
sudo ln -s /etc/nginx/sites-available/grafana.conf /etc/nginx/sites-enabled/grafana.conf
sudo nginx -t && sudo systemctl reload nginx

# 3) TLS-Zertifikat holen (Certbot schreibt die 443-/Redirect-Zeilen selbst)
sudo certbot --nginx -d grafana.bidiac.de
```

Danach: `https://grafana.bidiac.de` (Login `admin` / `GF_ADMIN_PASSWORD`).

> Warum landest du aktuell auf der Anki-Seite? Weil `grafana.bidiac.de` per DNS
> schon auf den Server zeigt, es aber **noch keinen vhost** dafür gibt – nginx
> nimmt dann den ersten 443-Block (anki). Schritt 2–3 behebt das.

## In bestehendes Grafana/Prometheus einbinden (statt Stack)

Hast du schon Prometheus/Loki, brauchst du den Stack nicht:

1. Prometheus-Scrape-Target ergänzen: `host_or_ip:9777` (siehe
   `prometheus/prometheus.yml`).
2. Promtail/Alloy auf `events.jsonl` + `noctua.log` zeigen lassen
   (siehe `promtail/promtail-config.yml`).
3. In Grafana `grafana/dashboards/noctua.json` importieren und die Datenquellen
   „Noctua-Prometheus"/„Noctua-Loki" zuordnen (bzw. UIDs `noctua-prometheus` /
   `noctua-loki` anlegen).
