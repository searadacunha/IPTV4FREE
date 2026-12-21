# Sport en direct: who shows what (2026-12-21)

Made by `tools/sport_grids.py`: 6 fixtures of the next days (ESPN's public API) matched against 11 TV guides (epgshare01: PT1, BR1, BR2, BEIN1, US_SPORTS1, SA2, AE1, FR1, ES1, UK1, IT1). A channel is listed when one of its programmes names both teams and is on air 15 minutes after kick-off. The app does the same on the guides it loads (Portugal always), so the Portuguese column is checked match by match on the TV.

Usual broadcaster in Portugal (`pt`), from the press of December 2026 and the guides: soccer/afc.champions: id:Canal11.pt, canal11; soccer/eng.1: dazn; soccer/esp.1: dazn; soccer/fra.1: sporttv; soccer/ger.1: dazn; soccer/ita.1: sporttv; soccer/ksa.1: sporttv; soccer/ksa.kings.cup: sporttv; soccer/ksa.super.cup: sporttv; soccer/por.1: sporttv; soccer/uefa.champions: sporttv, dazn; soccer/uefa.europa: sporttv, dazn; soccer/uefa.europa.conf: sporttv, dazn; soccer/uefa.nations: id:RTP1.pt, sporttv.

## soccer/eng.1

| Country | Channel | Matches | In IPTV4FREE |
|---|---|---:|---|
| br | ESPN | 2 | none |
| pt | DAZN 1 | 1 | official app dazn |
| fr | CANAL+FOOT | 1 | official app canalplus |
| fr | CANAL+LIVE 1 | 1 | none |
| uk | talkSPORT | 1 | free stream in the catalog |
| uk | SkySp PL HD | 1 | none |
| uk | SkySpMainEvHD | 1 | none |
| it | Sky Sport Uno | 1 | none |
| it | Sky Sport 4K | 1 | none |
| it | Sky Sport Calcio | 1 | none |

## soccer/esp.1

| Country | Channel | Matches | In IPTV4FREE |
|---|---|---:|---|
| it | DAZN 1 | 1 | official app dazn |

## soccer/por.1

| Country | Channel | Matches | In IPTV4FREE |
|---|---|---:|---|
| br | ESPN 4 | 3 | none |
| pt | SPORT TV2 HD | 2 | official app sporttv |
| pt | SPORT TV1 HD | 2 | official app sporttv |
| br | ESPN | 2 | none |

## Sources of the usual broadcasters (December 2026)

- Premier League and LaLiga on DAZN in Portugal, Serie A, Ligue 1 and the Saudi Pro League on SPORT TV:
  [Marketeer, DAZN ou Sport TV? 2026/27](https://marketeer.sapo.pt/dazn-ou-sport-tv-o-guia-para-escolher-onde-ver-desporto-em-2026-27/).
- Champions League: SPORT TV's first two picks, DAZN the others:
  [RTP](https://www.rtp.pt/noticias/futebol-internacional/dazn-reforca-direitos-da-liga-dos-campeoes-sporttv-com-primeiras-escolhas_d1738135).
- Saudi Pro League abroad: Band, Canal GOAT (YouTube) and SporTV in Brazil, Xsports two matches a round, Thmanyah in the
  Middle East, free YouTube streams in some markets: [SportBusiness](https://www.sportbusiness.com/news/spl-turns-to-creators-in-footballco-tie-up/),
  [Sportcal](https://www.sportcal.com/media/xsports-adds-saudi-pro-league-to-soccer-rights-stable/).
- LiveModeTV, free on YouTube in Portugal (CazéTV's company): [ECO](https://eco.sapo.pt/descodificador/o-que-e-a-livemodetv-e-porque-a-erc-ameaca-multar-um-canal-de-youtube/).
  Its official channel is `@livemodetv_pt` (verified, about a million subscribers); `@LiveModeTV` and
  `@LiveModeTVPortugal` are not it.
- "51 Kuwait": the listings name it for Kuwait's own league (KTV Sport), not for Al-Nassr; no guide of this run shows it.
- AFC Champions League Elite: Canal 11, named for Portugal by [the AFC itself](https://www.the-afc.com/en/club/afc_champions_league/where_to_watch.html).
  Its free international feed carried the same live show as Canal 11's guide on 2026-12-21; a match may still be left out of
  it, so it stays "to be confirmed". The AFC shows Al Nassr - Al Wasl (27 December) on YouTube, everywhere but in Portugal.
- UFC: no source names a broadcaster for Portugal (ufc.com, the press, SPORT TV's and DAZN's schedules, 2026-12-21). The app says
  "no known source", not that there is none.

## What the app reads itself

The fixtures (ESPN), [SPORT TV's guide page](https://www.sporttv.pt/guia) (ten days, live programmes only), DAZN Portugal's
schedule (seven days, with what is free with an account and what is pay-per-view) and the light page of 94 official YouTube
accounts (`assets/youtube.json`). Hours are kept in UTC and shown in the TV's time zone; checked on 2026-12-21 against ESPN for
the matches both announce.
