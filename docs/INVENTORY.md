# BellmanBoard — инвентаризация черновика (этап чистовика v2)

Дата снятия: 2026-12-06 (America/Edmonton). Код новой версии на этом этапе
не писался, черновик не менялся: только чтение кода и GET-запросы после
входа стендовыми аккаунтами (единственный POST — сам логин).

## Источники и метод

- Код черновика: `~/workspace/projects/hotel-ops-bot`, HEAD `526d649`
  (`hotelops/webpanel.py` — маршруты и страницы, `hotelops/protopanel.py` —
  навигация и домашние блоки, `hotelops/roles.py` — матрица разрешений
  GM/FOM, `hotelops/role_presets.py` — каталог 12 ролей, их пресеты,
  блоки и data-access, `hotelops/blocks.py` — библиотека блоков).
- Живой сайт: https://bellmanboard.com, стенд «Hotel #1» (87 номеров:
  Main Building 101–124 / 201–224 / 301–323 + West Wing WW-01…WW-16).
  Проверены все 12 стендовых аккаунтов (`gm@`, `fom@`, `ops@`, `agm@`,
  `rdm@`, `gsm@`, `fos@`, `gss@`, `ehk@`, `hks@`, `checker@`,
  `maintenance@` — все `@hotel1.example`). Пароль в документы не пишется.
- Решения владельца: `~/MEMORY.md` (секции BellmanBoard) и
  `~/workspace/your_files/bellmanboard-role-functions-2026-11-18.md`
  с поправками владельца от 19.11.2026 (см. TRANSFER_TABLE.md).
- HTML-снимки главных экранов под General Manager и Maintenance:
  `docs/draft-pages/` (см. раздел 6). Снимки сделаны 2026-12-06; данные
  в них — стендовые (standseed), не боевые.

Обозначения доступности: **200** — страница отдаётся роли; **403** —
нейтральный отказ «This page is not available» (страница не называет,
что за ней); **404** — маршрута нет.

## 1. Сводная матрица доступности (живой сайт, 2026-12-06)

| Страница | GM | FOM | OM (ops) | AGM | RDM | GSM | FOS | GSS | EHK | HKS | Checker | Maint. |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| /day (Load the day) | 200 | 200 | 200 | 200 | 200 | 200 | 200 | 200 | 200 | 200 | 403 | 403 |
| /rooms | 200 | 200 | 200 | 200 | 200 | 200 | 200 | 200 | 200 | 200 | 200 | 200 |
| /tickets | 200 | 200 | 200 | 200 | 200 | 200 | 200 | 200 | 200 | 200 | 200 | 200 |
| /room-inspections | 200 | 200 | 200 | 200 | 200 | 200 | 403 | 200 | 200 | 200 | 200 | 403 |
| /photos | 200 | 200 | 200 | 200 | 200 | 200 | 403 | 200 | 200 | 200 | 200 | 403 |
| /handover | 200 | 200 | 200 | 200 | 200 | 403 | 200 | 403 | 200 | 200 | 403 | 200 |
| /day-log | 200 | 200 | 200 | 200 | 200 | 403 | 200 | 403 | 200 | 200 | 403 | 200 |
| /guest-requests | 200 | 200 | 200 | 200 | 200 | 200 | 200 | 200 | 200 | 200 | 403 | 403 |
| /reports | 200 | 403* | 200 | 200 | 403* | 403* | 403* | 403* | 403* | 403* | 403 | 403 |
| /stats | 200 | 403* | 200 | 200 | 200 | 403 | 403 | 403 | 403 | 403 | 403 | 403 |
| /staff | 200 | 403* | 200 | 200 | 403 | 403 | 403 | 403 | 403 | 403 | 403 | 403 |
| /history | 200 | 403* | 200 | 200 | 403 | 403 | 403 | 403 | 403 | 403 | 403 | 403 |
| /vacation | 200 | 403 | 200 | 200 | 403 | 403 | 403 | 403 | 403 | 403 | 403 | 403 |
| /settings | 200 | 403 | 200 | 200 | 200† | 403 | 403 | 403 | 200† | 403 | 403 | 403 |
| /profile | 200 | 200 | 200 | 200 | 200 | 200 | 200 | 200 | 200 | 200 | 200 | 200 |
| /supplies (отдельный маршрут) | 404 | 404 | — | — | — | — | — | — | — | — | — | 404 |

\* /reports открывается роли без `reports.view`, если ей назначен хотя бы
один шаблон отчёта (шаблон = сам грант; список внутри фильтруется по
назначенным). На стенде 2026-12-06 назначений этим ролям нет, поэтому 403.
Для FOM дополнительно работают «окно отпуска» (vacation) и разовые
делегации (RoleGrant) от GM — через них FOM может открывать /reports,
/stats и (только делегацией) /staff и /history; каждое такое открытие
пишется в журнал доступа. На стенде окно не открыто — 403.
† /settings у RDM и EHK — урезанная версия: Hotel settings, Cleaning
standards, Day rules, Supplies, Rooms. Разделов приглашений и аккаунтов
там нет (проверено живым GET 2026-12-06).

Прочие маршруты (по коду, гейты в скобках): `/` — редирект на /rooms
(у кого нет rooms.view — домашняя композиция блоков своей роли);
`/board/tv` (rooms.view/overview.view + фича tv_mode); `/alerts`
(overview.view или today.view); `/api/board` (поллинг доски, 15 с);
`/api/staff-live` (people.view — фактически GM-контур); `/evidence` —
редирект на /room-inspections; `/report-templates*` — редиректы на
/reports*; `/eod/fom.xlsx|pdf` (handover.export или today.export);
`/reports/<файл>.xlsx|pdf` — легаси-скачивания пресетного генератора
(см. TRANSFER_TABLE, исключение №3); `/login`, `/forgot`, `/2fa`,
`/2fa/setup`, `/invite…` — публичный контур входа; `/admin*` —
платформенный контур владельца/оператора/сисадмина, отельным аккаунтам
всегда 403.

## 2. Экраны: что делают, кнопки, куда пишется, кто видит результат

Ниже — поведение по коду (`webpanel.py`/`protopanel.py`/`spotchecks.py`/
`report_templates.py` и др.) и по живым снимкам. POST-обработчики в ходе
инвентаризации НЕ вызывались; их последствия описаны по коду обработчиков
и таблицам, в которые они пишут.

### 2.1. Вход, профиль, безопасность (все роли)
- `/login` — email+пароль; при включённой 2FA — второй шаг `/2fa`
  (TOTP). Неудачи считает login_guard (блокировка после серии).
  Переключатель языка EN/FR на странице входа (кука `bb_lang`),
  переключатель Mobile/Desktop — презентационный.
- `/profile` (200 у всех) — только своё: имя/email, смена пароля,
  включение/выключение 2FA, язык профиля. Чужих данных не показывает.
- Результат логина — сессия `bb_session`; после входа все роли, кроме
  лишённых доски, приземляются на /rooms.

### 2.2. Rooms — `/rooms` (все 12 ролей)
- Доска номеров дня по зданиям/этажам (Main Floor 1–3, West Wing),
  статусы плиток, автоподгрузка `/api/board` каждые 15 с (без перезагрузки
  меняются класс плитки и подпись статуса). Под доской — план этажа
  (на стенде подпись «Demonstration floor plan» — демо-план) и ссылка
  на TV-доску.
- Под доской у каждой роли — её домашняя композиция блоков из пресета
  (`role_presets.blocks`, рендер `protopanel.render_block`): метрики,
  статистика, живые таймеры, шаблоны отчётов, фото, тикеты, расходники,
  объявления, lost&found, DND, табель, журнал дня, передача смены,
  заявки гостей, инспекции — в составе роли (раздел 3). То есть /rooms
  в черновике — одновременно и доска, и «главная» роли.
- Кнопки/формы (у ролей с `rooms.edit`): «Room actions» — POST
  `/rooms/action`: Mark URGENT, Guests still in (OCCUPIED), Release
  (READY), Do Not Disturb (DND), Release DND, Return from out-of-order
  (CLEAR); пишется в day_rooms/журнал, результат видят все с доской.
  «Reassign a room» — POST `/rooms/assign` (переназначение горничной).
  Приёмка/возврат номера: POST `/rooms/accept`, `/rooms/inspect`,
  `/rooms/return` (accept без фото для spot-check номера ядро отклоняет).
- Блок «Do Not Disturb — re-checks»: очередь перепроверок DND, форма
  POST `/dnd/resolve` (Cleaned / Still DND / Guests left) — пишет исход
  перепроверки, сводка дня по DND видна также в Handover.
- Блок «Waiting for a decision» (где включён): очередь ожидающих —
  неподтверждённые уборки, DND-перепроверки и пр., с возрастом ожидания
  цветными порогами (<15 / 15–44 / 45+ мин). Возраст ожидания — не время
  уборки; блок специально не показывает длительности.
- Невидимое на скриншоте: глубокая уборка (deep-clean rotation) —
  блок на /rooms при включённой фиче: номера к уборке, задачи дня, история,
  форма даты последнего deep clean (POST `/deep-clean/last`).

### 2.3. Day — `/day` «Load the day» (все, кроме Checker и Maintenance)
- Гейт: фича `manual_day_load` отеля; без неё маршрут закрыт всем
  отельным аккаунтам и пункт уходит из меню.
- Импорт файла Opera (.csv/.xlsx) — POST `/import`: читаются номер,
  тип уборки и флаги; колонки с именами гостей игнорируются и не
  сохраняются (прямо написано на странице: «file import, not a live
  Opera integration»). Ручная загрузка списком — POST `/day/load`
  (номер + checkout/stayover/full + флаги early/late/occupied).
- Прачечная: POST `/day/laundry` (позиция + количество строкой).
  Общественные зоны: POST `/day/zones`. Вечерний turndown (фича):
  POST `/day/turndown`. Кастомные поля дня (фича custom_fields):
  POST `/day/custom-fields`.
- Всё пишется в план дня (day_rooms, laundry_plan, zones) — результат
  виден всем ролям на доске и в боте персонала (списки горничных).

### 2.4. Tickets — `/tickets` «Maintenance» (все 12 ролей)
- Очереди дня: «Waiting for your decision» (TRIAGE) — кнопки решения
  POST `/tickets/triage`: Out of order / Urgent repair / Deferred
  (+ Delete — POST `/tickets/delete`, только при праве delete);
  возраст ожидания показывается всем менеджерам. «With the technician»
  (OPEN/IN_PROGRESS), «Done today» (DONE). «Out of order (n)» — список
  OOO-номеров; для «Repaired — waiting for CLEAR» кнопка CLEAR
  (POST `/rooms/action`).
- «Report a problem» — POST `/tickets/problem`: собственная заявка
  менеджера уходит сразу технику (минуя TRIAGE); аварии (протечка и
  т.п.) автоматически urgent + номер выводится из продажи.
- Внутри той же страницы (фиче-флаги отеля): Lost & Found (поиск,
  POST `/lost-found/add`, смена статуса POST `/lost-found/status`;
  фото — только через бот), Supplies & stock (остатки/par, POST
  `/inventory/restock`), Preventive maintenance (активы, расписания,
  просрочки; POST `/pm/asset-add`, `/pm/schedule-add` и др.),
  Incidents/Glitch log, Rounds (обходы), Minibar — последние три на
  стенде Hotel #1 не развёрнуты в снимке GM (пустые при выключенных
  фичах). Кастомные поля и теги тикетов — за фичами custom_fields /
  task_tags (по умолчанию выкл.).
- Кто видит результат: очереди видят все с `maintenance.view`;
  исполнительский цикл (принять/в работу/готово) ведёт Maintenance
  через бот/панель — статусы меняются в тех же очередях у всех.
  Примечание: на снимках 2026-12-06 открытых тикетов в TRIAGE/работе
  на странице Maintenance не было (0 waiting / 0 with technician),
  поэтому кнопок цикла техника в снимке нет — они есть в коде
  очередей и в боте.

### 2.5. Room Inspections — `/room-inspections` (все, кроме FOS и Maintenance)
- Гейт `evidence.view`. Старое имя раздела — Evidence; `/evidence`
  редиректит сюда.
- «Random spot checks»: задачи случайных проверок дня — номер, момент
  срабатывания, статус (Waiting/Checked/Missed), проверяющий, ссылка
  на фото. Механика (`spotchecks.py`, не видна на скриншоте):
  моменты дня рисует seeded RNG (hotel+date), по умолчанию 2 раза в
  день (`spot_checks_per_day`), окно 09:00–17:00; номер выбирается В
  МОМЕНТ срабатывания из готовых к проверке (убранные checkout со
  статусом PENDING), не утром; пустой пул — момент ждёт следующую
  готовую комнату; напоминание через 45 мин; незакрытая к концу дня
  задача становится MISSED и видна здесь и в Handover; приёмка
  spot-check номера без фото отклоняется ядром.
- «Checks today»: проверки дня с подписью — кто принял/вернул номер
  и когда (inspected_by_name + время). «One room's record»: GET-форма
  по номеру — история номера за 31 день (уборки, проверки, фото,
  тикеты номера).
- Страница по построению без длительностей уборок: времена начала/
  конца и стандарты в выборку не попадают (комментарий в коде
  `_evidence_page`).

### 2.6. Photos — `/photos` (все, кроме FOS и Maintenance)
- Фотоархив: дни (последние 30), номера, наборы «до/после» по
  checkout-уборкам (правило фото — комплекты до и после), файлы —
  `/photos/file/<id>` за тем же гейтом (records.view или evidence.view).

### 2.7. Handover — `/handover` (GM, FOM, OM, AGM, RDM, FOS, EHK, HKS, Maintenance)
- Сводка конца дня: Waiting for a decision, DND, Open repairs,
  Rooms not finished, Out of order, End of day — пакеты EOD
  (`/eod/fom.xlsx|pdf`, операционные, без времён уборок).
- «Handover comments»: лента комментариев дня (время, автор + роль,
  текст), форма POST `/handover/comment` — пишет `svc.add_handover_comment`;
  читают и пишут все, у кого открыт раздел.

### 2.8. Day log — `/day-log` (те же, кроме GSM, GSS, Checker)
- Журнал дня целиком: кто, что, какой номер, начало и конец —
  GET-фильтр по дате/типу. Гейт тот же `handover.view`.

### 2.9. Guest requests — `/guest-requests` (все менеджерские роли; нет у Checker и Maintenance)
- Внутренняя очередь обращений гостей: «New guest request» — POST
  `/guest-requests/create` (номер, тип, текст); по каждой открытой:
  смена статуса (POST `/guest-requests/status`: new/in_progress/done/
  closed), Assign (POST `/guest-requests/assign`), Delete (POST
  `/guest-requests/delete`). Пишется в guest_requests; результат виден
  всем с `guest.view`.
- Отдельно от очереди: карточка переписки с гостями на домашних
  блоках (guest messaging канала отеля) — ответы гостю (POST
  `/guest/reply`), создать тикет из обращения (`/guest/ticket`),
  закрыть обращение (`/guest/close`), письма гостям по шаблонам
  (`/guest/letter-send`, настройки `/guest-letters/*`). Отправка
  реально уходит только при подключённом гостевом канале отеля;
  иначе честно фиксируется `no_channel`.

### 2.10. Reports — `/reports` (GM, OM, AGM полностью; остальным — только назначенные шаблоны)
- Единая страница с 2026-11-20: шаблонная система. GM-контур
  (GM/OM/AGM): «Upload a template» — POST `/reports/upload`
  (.xlsx/.csv/.txt/.md): система разбирает форму примера (заголовок,
  секции, таблицы, итоги) и привязку колонок к данным. «Mapping &
  roles» — POST `/reports/mapping`: получатель (email), назначение
  шаблона ролям, привязка колонок. Активация — POST `/reports/active`.
- Любая роль со шаблоном: форма Generate (период From–To) — POST
  `/reports/generate` → run; Preview `/reports/run?id=`, Download
  `/reports/download?id=`; Send — POST `/reports/send` (получателю
  шаблона или вверх по пирамиде отчётности к непосредственному
  руководителю; ступеньки — только включённые роли отеля).
  Ячейки без данных помечаются «no data», не выдумываются.
- Внизу — «Generated files»: архив сгенерированных файлов.
  На странице также (фичи): incident-агрегат и CapEx-блок.
- Легаси: прямые адреса `/reports/daily.xlsx`, `…/staff.pdf`,
  `…/payroll.xlsx` и др. до сих пор обслуживаются кодом
  `_report_download` (пресетный генератор), хотя из интерфейса
  страницы генератор убран (см. исключение №3 в TRANSFER_TABLE).

### 2.11. Statistics — `/stats` (только GM, OM, AGM, RDM)
- Гейт `stats.view`/`analytics.view`. Desktop: период — СВОБОДНЫЕ
  даты From–To (пресеты 7/30/90 удалены; невалидный диапазон честно
  откатывается на последние 30 дней с пометкой). Mobile-вариант той
  же страницы в коде до сих пор использует пресеты day/week/month
  (расхождение с решением владельца — см. TRANSFER_TABLE).
- Состав: карточки-цифры, Team productivity, Rooms per hour,
  Housekeepers — efficiency, Rooms cleaned, Average clean time,
  Within standard, Time & shifts, Where the hours went, Rooms
  (cleans by type, busiest rooms), Maintenance (tickets by room,
  repairs completed), Laundry & public areas, Trend by day; графики
  PNG — `/stats/chart/<section>.png`, эффективность —
  `/stats/<id>/efficiency*.png`.
- Список людей периода: имя → `/stats/<id>` — персональная страница:
  средние против стандартов отеля, правило фото, проблемные номера,
  сравнение с командой; у каждого сотрудника свой стабильный цвет
  графиков. Agency-персонал — отдельной группой.
- «Housekeeping day» — таблица одного дня (смены, перерывы, часы,
  outs/stayovers/full по зданиям, allotted/consumed/saved).
- Статистика живёт ТОЛЬКО здесь: на /staff ссылок на неё нет
  (прямой адрес /staff/<id> — 404 по построению).

### 2.12. Staff — `/staff` (только GM, OM, AGM)
- Состав персонала: имя, WhatsApp/телефон, «Right now» (живой статус;
  подгрузка `/api/staff-live`, гейт people.view), Deactivate — POST
  `/staff/deactivate` (строка не удаляется). «Add a person» — POST
  `/staff/add` (имя, телефон, роль). Смена роли — POST `/staff/role`.
- «Message the team» — POST `/staff/announce` (объявление персоналу,
  уходит в бот; подтверждения прочтения), напоминание — POST
  `/staff/announce-remind`. Недавние объявления — списком.
- Никакой статистики и ссылок на неё на странице нет (ядро продукта —
  статистика только в /stats).

### 2.13. History — `/history` (только GM, OM, AGM)
- Архивная страница записей/отчётов прошлых дней (records). Периодных
  ограничений в коде страницы нет.

### 2.14. Vacation — `/vacation` (только GM, OM, AGM)
- Окно отпуска GM: открывает FOM разделы Reports и Statistics на
  целые дни; разовые делегации (RoleGrant) — по одному разделу,
  включая Staff & History (окно её не открывает никогда). Отзыв —
  мгновенный. Всё, что FOM открывает через окно/делегацию, пишется
  в журнал доступа на этой же странице. Статус в чистовике — см.
  «ВОПРОС ВЛАДЕЛЬЦУ» №1 в TRANSFER_TABLE.

### 2.15. Settings — `/settings`
- GM/OM/AGM (полная версия): Hotel settings (реквизиты отеля) —
  POST `/settings/save`; Cleaning standards (здание × тип уборки ×
  минуты; стандарты задаёт персонал отеля); Day rules; Supplies —
  каталог расходников с категориями и подкатегориями (POST
  `/inventory/category-add`, `/inventory/subcategory-add`,
  rename/toggle, `/inventory/item-add`, item-edit: название/единица/
  par/placement, item-toggle); Rooms (реестр номеров); Team access —
  invitations (POST `/settings/invite`: имя, email, роль — включая
  «Custom role: …», отзыв `/settings/invite/revoke`); Hotel accounts
  (активация/деактивация — POST `/settings/account-active`).
  На странице GM также живёт переключатель ролей отеля и матрица
  кастомных ролей (контур /admin/roles — см. исключение №5).
- RDM и EHK (урезанная версия, проверено живым GET): Hotel settings,
  Cleaning standards, Day rules, Supplies, Rooms — без приглашений,
  аккаунтов и ролей.
- Переключатель «View as» в шапке GM (и владельца платформы):
  GET `/view-as/<role>` ставит куку просмотра чужой роли. В финальном
  продукте отсутствует — исключение №1 в TRANSFER_TABLE.

### 2.16. Alerts, TV board, прочее
- `/alerts` — лента событий дня для менеджеров: у GM — с временами
  и цифрами, у FOM — только операционные подписи.
- `/board/tv` — ТВ-доска в лобби: только статусы номеров, без времён
  и длительностей; выключается фичей tv_mode.
- `/api/v1/*` — внешний API (day, hotel, reports) по токенам; SCIM/
  SSO/webhooks настраиваются в /admin/integrations и /admin/api.
- PMS в черновике: только файловый импорт Opera на /day (см. 2.3);
  живой интеграции нет; в /admin/integrations есть контур настройки
  PMS-подключений платформы.

### 2.17. Платформенный контур `/admin` (по коду; стендовых аккаунтов
платформы в задании не было, живым GET не проверялся)
- Owner: Our hotels (подключение отелей, плашки включения ролей
  отеля, приглашение GM, test-toggle, delete), Hotel features
  (фиче-флаги отелей), Reports (определения отчётов платформы),
  Roles (матрица кастомных ролей), Room stock, Automation,
  Integrations (PMS), API, SSO/SCIM, Operators, Tech (диагностика,
  бэкапы, restore).
- Sysadmin: только техника (tech, бэкапы, журналы) — без данных отелей.
- Operator: контур из времён конструктора — статус роли открыт
  (вопрос №2 в TRANSFER_TABLE).

### 2.18. Персонал без веб-панели (по коду `engine.py`/`messages.py`)
- Горничные — только бот персонала: свой список номеров, старт/финиш
  уборки, фото до/после, создать заявку на ремонт, расходники по
  категориям, объявления (чтение), отметки DND. Время уборок и
  стандарты в цифрах бот им не показывает.
- Живым GET в рамках этой инвентаризации бот не проверялся.

## 3. Роли: состав домашних блоков и ключевые отличия

Состав — `role_presets.PRESETS[key].blocks` (порядок = порядок на
/rooms), доступность страниц — матрица раздела 1 (живой сайт).

- **General Manager** (gm@, база GM): блоки — rooms_board, floor_plan,
  metrics, tv_board, employee_stats, team_stats, charts, live_timers,
  reports, photos, maintenance, supplies, announcements, lost_found,
  dnd, payroll, day_journal, handover, guest_requests, inspections.
  Всё по отелю, включая Staff, History, Vacation, Settings полные,
  табель и расчёт (`payroll` — только этот контур и его дубли).
- **Operations Manager** (ops@, CUSTOM, права = пресет GM целиком):
  те же блоки и страницы, что GM (полный дубль, решение 19.11.2026).
- **Assistant General Manager** (agm@, CUSTOM, права = пресет GM):
  то же, что GM/OM (полный дубль).
- **Rooms Division Manager** (rdm@, CUSTOM): блоки — rooms_board,
  floor_plan, metrics, tv_board, employee_stats, team_stats, charts,
  live_timers, photos, maintenance, supplies, announcements,
  lost_found, dnd, day_journal, handover, guest_requests, inspections.
  Статистика есть; /reports — 403 без назначенного шаблона; /staff,
  /history, /vacation — 403; /settings — урезанные.
- **Front Office Manager** (fom@, база FOM): блоки — rooms_board,
  floor_plan, metrics, live_timers, tv_board, maintenance, photos,
  announcements, lost_found, dnd, day_journal, handover,
  guest_requests, inspections. Разделов GM в интерфейсе нет вообще;
  /reports и /stats — только через окно/делегацию GM или назначенный
  шаблон (для /reports). FOM — отдельный интерфейс, не GM с запретами.
- **Guest Service Manager** (gsm@, CUSTOM): блоки — rooms_board,
  live_timers, guest_requests, photos, lost_found, dnd, day_journal,
  maintenance, announcements. Страницы: day, rooms, tickets,
  room-inspections, photos, guest-requests, profile. Handover и
  day-log при этом 403 — хотя блок handover/day_journal в пресет не
  входит, блок day_journal входит, а его страница закрыта (несостыковка
  пресета и гейтов, отмечена в TRANSFER_TABLE).
- **Front Office Supervisor** (fos@, CUSTOM): блоки — rooms_board,
  live_timers, tv_board, lost_found, dnd, maintenance, day_journal,
  handover, guest_requests, announcements. Страницы: day, rooms,
  tickets, handover, day-log, guest-requests, profile.
  Room-inspections и photos — 403 (нет evidence.view).
- **Guest Service Supervisor** (gss@, CUSTOM): как GSM по правам
  (`_GUEST_SERVICE_PERMS`): блоки — rooms_board, live_timers,
  guest_requests, photos, lost_found, dnd, day_journal, maintenance.
  Страницы — как GSM (handover/day-log 403 при блоке day_journal).
- **Executive Housekeeper** (ehk@, CUSTOM): блоки — rooms_board,
  live_timers, photos, maintenance, supplies, dnd, announcements,
  day_journal, handover, guest_requests, inspections. Страницы +
  урезанные /settings (стандарты уборок и расходники — её контур).
  Статистики и таймеров как раздела нет (таймеры — блоком на /rooms).
- **Housekeeping Supervisor** (hks@, CUSTOM): блоки — rooms_board,
  live_timers (!), photos, maintenance, dnd, handover, announcements,
  supplies, guest_requests, inspections. **Живая проверка 2026-12-06:
  на её /rooms реально рендерится блок «Live timers»** — прямое
  противоречие действующему решению владельца (таймеров у супервайзера
  хаускипинга нет никогда). См. TRANSFER_TABLE, строка «Таймеры — HKS».
- **Room Checker** (checker@, CUSTOM): блоки — photos, rooms_board,
  inspections, maintenance, dnd. Страницы: rooms, tickets,
  room-inspections, photos, profile. Таймеров нет (единственная роль
  каталога вне TIMER_ROLES в коде). Ни времени, ни статистики,
  ни гостевых данных.
- **Maintenance** (maintenance@, CUSTOM): блоки — maintenance,
  rooms_board, live_timers, floor_plan, handover, supplies. Страницы:
  rooms, tickets, handover, day-log, profile. Основной рабочий
  инструмент — /tickets (очереди и цикл заявок) и блоки на /rooms
  (свои ремонты в работе с таймерами — техники таймеры видят).
  Статистики, staff, settings, guest-requests, room-inspections —
  403 (нейтральный отказ).

Общие правила черновика, не видимые на скриншоте:
- Таймеры в коде: `TIMER_ROLES` = весь каталог, кроме room_checker
  (поэтому HKS и Maintenance с таймерами; горничные аккаунта не имеют).
- Статистика в коде: `STATS_ROLES` = GM, OM, AGM, RDM — совпадает
  с решением владельца; обходной путь FOM (окно/делегация) — отдельно.
- Отчётность — пирамида: адресат отчёта роли — её непосредственный
  руководитель среди ВКЛЮЧЁННЫХ ролей отеля; нет ступеньки — отчёт
  идёт выше; GM — над пирамидой, доступ без ограничений.
- Роли отеля включаются плашками владельцем платформы
  (`hotel_roles`); выключение роли мгновенно закрывает её аккаунтам
  рабочее пространство. Приглашать можно только во включённые роли.
- Изоляция по отелям: аккаунт видит только свой отель (hotel_id во
  всех выборках).
- Языки панели: EN + FR (`i18n.SUPPORTED = ("en","fr")`); русской
  локали в панели нет (в коде прямо: Russian is NOT here). Файлы
  отчётов — всегда английские.
- Должности на экране — полными названиями (General Manager, Front
  Office Manager и т.д.); ключи GM/FOM — только внутренние.

## 4. Что не видно на скриншотах (сводно)
- Автополлинг доски (15 с) и живых статусов персонала.
- Seeded RNG моментов spot-check, окно 09:00–17:00, напоминание 45 мин,
  MISSED в конце дня, запрет приёмки spot-check без фото.
- Пирамида отчётности и фильтр «роль видит только назначенные шаблоны».
- Журналирование открытий FOM через окно/делегацию; мгновенная потеря
  доступа при выключении роли отеля или отзыве делегации.
- Login guard, 2FA-челленджи, сессии.
- Фиче-флаги отеля (manual_day_load, tv_mode, inventory, lost_and_found,
  dnd_process, preventive_maintenance, incidents, rounds, minibar,
  turndown, custom_fields, task_tags, payroll_export, agency_letter,
  announcements, guest_messaging и др.): выключенная фича убирает и
  блок, и (где применимо) маршрут.
- Данные стенда — standseed: история месяца, демо-план этажа, аккаунты
  Hotel #1. Это не поведение продукта для боевого отеля.

## 5. Расхождения черновика с действующими решениями владельца
(детально — TRANSFER_TABLE.md)
1. HKS видит Live timers (код и живой сайт) — решение владельца:
   таймеров у супервайзера хаускипинга нет.
2. Мобильный /stats до сих пор на пресетах day/week/month — решение:
   свободные даты, пресеты удалены.
3. Легаси-адреса пресетного генератора отчётов живы в коде.
4. Переключатель View as присутствует у GM (и владельца).
5. Кастомные роли/матрица и приглашения в «Custom role» — при
   решении «конструктора нет, роли — фиксированный каталог».
6. GSM/GSS: блок day_journal в пресете при закрытых /handover и
   /day-log (403) — внутренняя несогласованность черновика.
7. RDM: /settings открыты (стандарты/расходники) при закрытых
   /reports без шаблона — зафиксировано как факт, статус — в таблице.

## 6. Снимки состояния (draft-pages/)
Снято 2026-12-06 с https://bellmanboard.com, GET после входа, файлы —
полный HTML ответов (включая 403/404-страницы ошибок там, где раздел
роли недоступен):
- GM: `gm-rooms.html` (200), `gm-stats.html` (200), `gm-tickets.html`
  (200), `gm-guest-requests.html` (200), `gm-supplies.html`
  (404 — отдельного маршрута нет), `gm-day-log.html` (200),
  `gm-handover.html` (200), `gm-room-inspections.html` (200),
  `gm-reports.html` (200), `gm-staff.html` (200),
  `gm-settings.html` (200).
- Maintenance: `maintenance-rooms.html` (200),
  `maintenance-stats.html` (403), `maintenance-tickets.html` (200),
  `maintenance-guest-requests.html` (403),
  `maintenance-supplies.html` (404), `maintenance-day-log.html` (200),
  `maintenance-handover.html` (200),
  `maintenance-room-inspections.html` (403),
  `maintenance-reports.html` (403), `maintenance-staff.html` (403),
  `maintenance-settings.html` (403).
