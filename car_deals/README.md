# Car Deals – oferte de mașini electrice în Home Assistant

Add-on care caută anunțuri pe site-urile alese de tine, aplică filtrele tale și îți trimite un raport cu ofertele bune
(notificare pe telefon + senzor `sensor.car_deals_count` + panou „Oferte mașini” în bara laterală).

## Cum îl configurezi (Setări → Add-on-uri → Car Deals → Configurare)

| Opțiune | Ce face |
|---|---|
| `searches` | **Ce și unde cauți.** Intri pe Autovit / OLX / AutoScout24, pui filtrele (electric, preț, an), sortezi „cele mai noi” și **copiezi linkul din bara browserului** aici. Poți adăuga oricâte căutări, pe orice site. |
| `run_times` | **Când rulează**, ora locală din Home Assistant. Ex: `08:00` și `18:00`. |
| `max_price_eur` | Preț maxim în euro (anunțurile în lei sunt convertite cu `ron_per_eur`). |
| `min_range_km` | Autonomie minimă. |
| `min_year` | Anul minim de fabricație (pentru „max 2 ani” în dec. 2026: `2024`; anii egali cu limita sunt marcați „verifică luna înmatriculării”). |
| `max_listing_age_days` | Vechimea maximă a anunțului (ex: `4`). |
| `max_km` | Kilometraj maxim (`0` = fără limită). |
| `include_unknown_range` | `true` = păstrează și anunțurile unde autonomia nu poate fi aflată (marcate „verific-o”). |
| `include_keywords` / `exclude_keywords` | Cuvinte care trebuie / nu au voie să apară în titlu sau descriere. |
| `range_overrides` | Corectezi autonomia unui model: `mg4=350`. |
| `notify_service` | Ex: `notify.mobile_app_telefonul_tau` (îl găsești în Unelte dezvoltator → Acțiuni). Gol = fără notificare. |
| `notify_when_empty` | Trimite notificare și când nu e nicio ofertă. |
| `run_on_start` | Rulează o dată și la pornirea add-on-ului. |

După ce salvezi configurarea, repornește add-on-ul.

## Cum alege „ofertele bune”

* Anunțurile trec prin filtre (preț, an, km, autonomie, vechime, cuvinte cheie, doar electrice).
* Cele rămase sunt ordonate după scor: cât de **sub prețul pieței** sunt (față de mediana aceluiași model din rezultate, dacă
  sunt cel puțin 3 anunțuri), autonomie, kilometraj, dacă sunt **noi** sau dacă au **scăzut de preț** de la rularea anterioară.
* **Autonomia**: se citește din anunț când e scrisă; altfel se estimează din model (tabel în `app/ranges.py`, valori WLTP
  minime des întâlnite) și apare cu `*`. Verific-o mereu în fișa tehnică.
* **Vechimea anunțului**: se folosește data publicării când o oferă site-ul; altfel, ziua în care add-on-ul l-a văzut prima dată
  (la prima rulare, toate anunțurile contează ca „văzute azi”).

## Date expuse în Home Assistant

* `sensor.car_deals_count` – numărul de oferte; atribute: `new`, `last_run`, `deals` (primele 10).
* Eveniment `car_deals_report` – la fiecare rulare (poți construi automatizări pe el).

## Dacă un site nu returnează nimic

Add-on-ul citește JSON-ul pe care site-urile îl încorporează în pagină, nu selectori CSS. Dacă un site își schimbă
structura sau blochează cererile automate, în panou apare un mesaj la căutarea respectivă. Folosește secțiunea
**„Testează un link de cautare”** din panou: arată câte anunțuri a citit și salvează pagina în `/data/debug/last.html`,
ca să se poată ajusta parserul.

## Dezvoltare

```
cd car_deals
python3 -m unittest discover -s tests -t .
```
Doar biblioteca standard Python, fără dependențe externe.
