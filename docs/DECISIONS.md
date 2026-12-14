# Решения владельца (действующие), 07.12.2026

Источник: переписка с владельцем 07.12.2026 и документ «Десктопный дизайн и доступы»
(07.12.2026). Где эти решения расходятся с более ранними источниками
(MEMORY.md, role-functions 18.11, TRANSFER_TABLE), действуют решения ниже.

## Роли и доступ

- Аккаунт = человек, вход по своему логину и паролю, переключателя ролей нет.
- Роли отеля включает владелец платформы переключателями при подключении отеля.
  Переключатели — только для ролей; модули продукта всегда включены.
- **General Manager** — всё по своему отелю, единственный, кто управляет
  персоналом (создание аккаунтов, смена ролей, блокировка), табель и зарплата.
- **Assistant General Manager, Operations Manager** — всё, что есть у GM,
  **кроме управления персоналом**.
- **Rooms Division Manager** — контуры FOM + EHK, статистика и таймеры;
  без настроек отеля и без персонала.
- **Front Office Manager** — разделов GM нет совсем (персонал, настройки,
  статистика); отчёты — только шаблоны, назначенные ему GM.
- **Таймеры видят все менеджеры и Maintenance.** Не видят: Housekeeping
  Supervisor, Room Checker, горничные.
- **Страница статистики сотрудника** — только GM, AGM, OM.
- Guest Service Manager / Supervisor видят журнал дня.
- **Горничные — приложение на телефоне, без панели менеджеров** (решение
  07.12, вечер; WhatsApp-бот отменён полностью — дорого). Вход по логину и
  паролю, как у всех; телефон необязателен. См. раздел «Приложение горничной».

## Отпуск GM (делегирование)

- На время отпуска права GM **кроме управления персоналом** получает ближайшая
  ступенька ниже среди ролей, включённых в отеле. Порядок:
  Assistant GM → Operations Manager → Rooms Division Manager → Front Office Manager.
- Окно отпуска могут включить сам GM и владелец платформы.
- Всё журналируется; после окончания окна права возвращаются автоматически.

## Платформа

- **Operator** = администратор системы и техподдержка (бывший Sysadmin —
  объединён в Operator). Консоль: здоровье сервиса, ошибки с причинами и
  способами решения, журналы, бэкапы, синхронизация PMS. **Всегда видит данные
  отелей**; каждый просмотр пишется в журнал.
- **Owner** — подключение отелей, роли, приглашение GM, PMS, операторы, бэкапы.

## Интеграции

- Вход по умолчанию — свои логины и пароли.
- **API** (только чтение, ключ на отель, отзыв, журнал), **webhooks**
  (по умолчанию выключены, подпись HMAC, только внешние адреса) и **SSO**
  (OpenID Connect, включается владельцем на отель; сотрудник заранее заведён GM
  с той же почтой) — включены в объём 07.12.2026. Владелец включает каждую интеграцию
  отдельно для отеля (по умолчанию выключены) — это исключение из правила
  «модули всегда включены», так как это подключения к чужим системам. Боевая проверка SSO и
  webhooks — с реальной системой покупателя.
- **PMS:** данные подтягиваются автоматически раз в час. Пилот — **HotelKey**.
  Подключение любой PMS — настройкой (профиль сопоставления полей), без
  написания кода под каждую систему.

## Модули

- Включены всегда: **плановые ремонты, инциденты и обходы, мини-бар**.
- Не делаем: переписка с гостями, CapEx.

## Прочее

- Масштаб: на старте 5 отелей, в перспективе десятки.
- Перенос данных с bellmanboard.com не нужен: чистовик стартует с нуля.
- Сначала офлайн-версия, на домен — позже. Разработку ведёт Claude.
- Дизайн десктопной панели — один в один с утверждённым эталоном.

## Приложение горничной (07.12, вечер)

- WhatsApp-бот и всё, что с ним связано, удалены из проекта.
- Горничная входит с телефона по логину и паролю (логин без e-mail),
  интерфейс только английский и французский, выбирает сама.
- Экраны утверждены по макету «BellmanBoard — экраны горничной»:
  Start Shift / End Shift, выбор Rooms / Laundry / Public Areas, перерыв,
  My Plan, «Мои часы» (неделя с понедельника), Maintenance, More Actions,
  кнопки на двери: Do Not Disturb (номер ждёт, пока менеджер не снимет DND)
  и Guests still in (гости ещё не выехали: номер вернётся в раздачу через
  30 минут или раньше, если менеджер отпустит).
- **Железное правило: горничная номера не выбирает.** Очередь задаёт система
  (баланс по минутам стандартов, приоритет, срочные) или менеджер (назначить
  и закрепить, приоритет, «гости в номере — отложить»). My Plan — только
  просмотр.
- Фото 3 до и 3 после (на stayover фото не нужны — решение 08.12: Start, уборка, Stop); после третьего фото «после» номер готов сам (если в
  отеле есть Room Checker — уходит на проверку).
- URGENT: система отдаёт самой эффективной горничной не на перерыве,
  текущий номер ставится на паузу (время паузы не считается) и потом
  возобновляется.
- Горничная не видит никакого времени, кроме своих часов смен за неделю.
- Перерывы: вычитаются из часов или оплачиваются — решает каждый отель.
- Менеджеры (GM, AGM, OM, RDM, FOM, EHK) исправляют табели: закрыть забытую
  смену, поправить начало, конец, перерыв. Причина обязательна, история
  правок хранится, свою смену править нельзя, смены менеджеров правит только
  GM (у кого есть payroll).

## Решения 08.12

- **Приложение на экране «Домой»**: обновление каждые 30 секунд, вибрация,
  звук и уведомление при срочном номере. Push при закрытом приложении —
  после выхода на домен с HTTPS.
- **Фото**: только камерой из приложения; телефон уменьшает фото перед
  отправкой; на сервере фото хранятся **7 дней** (фото Lost & Found — с
  вещью).
- **Плохая связь**: фото ждут в телефоне и уходят сами; повтор не создаёт
  дублей; кнопки без сети предупреждают.
- **Обратная отправка в PMS**: статусы clean / inspected / dirty, адрес и
  тело настраиваются, повторы с паузами. Точный адрес HotelKey — после
  получения доступа к их API.
- **Проверка номеров**: если Room Checker нет — система случайно отбирает
  **25%** убранных номеров (не меньше доли за день). Пока менеджер не
  проверит с фото — номер «не готов к продаже». Экран проверки на телефоне
  (/inspect) — и для Room Checker. FOM получил право проверять.
- **Кнопки горничной**: из предложенных — только Lost & Found (фото + пара
  слов, номер подставляется сам).
- **Забытый выход**: предупреждение менеджеру через 45 мин без действий;
  автоматическое закрытие через 3 часа по времени последнего действия, с
  пометкой для проверки в «Табелях»; когда номеров нет — приложение
  предлагает закончить смену.
- **Сигналы менеджерам**: номер не готов к check-in, DND после 14:00,
  номер ждёт проверки > 30 мин, переработка, нет перерыва.
- **Трудовые правила**: переработка свыше 8 ч/день и 40 ч/неделю, перерыв
  после 5 ч — все пороги настраивает отель.
- **Статистика по номерам** (по просьбе заказчика) — графики: чаще всего
  убирались, дольше всего, возвраты с проверки, заявки, события у двери,
  по этажам; разбор одного номера.
- Пункты 9 и 10 (инструкция, сервер; юридическое для сети) — отложены.
- **Кнопки у двери по типу номера** (08.12): Do Not Disturb — только на
  stayover (гости живут и повесили табличку); Guests still in — только на
  check-out (гости ещё не выехали); на заезде (пустой номер) — ни одной.
  Сигнал «DND после 14:00» — только по stayover.

## Решения 08.12, вечер

- **Поздний выезд / «уберите после 13:00»**: время ставит менеджер на доске
  или приходит из PMS (колонка late check-out); до этого времени номер
  никому не выдаётся.
- **Приоритеты**: изначально ставит система — сначала выезды, потом заезды,
  потом stayover; приоритет из PMS (VIP, ранний заезд и т.п. — значения
  задаются в профиле PMS). Менеджер может поменять вручную, и ручное
  решение PMS уже не перезаписывает.
- **GPS при Start Shift**: координаты считываются один раз, при нажатии
  Start (с согласия горничной). Если она дальше заданного радиуса от
  отеля или не дала доступ — GM видит оповещение со ссылкой на карту.
  Во время смены место не отслеживается.
- **Планы для всех менеджеров** (/plans): список каждой горничной по
  порядку — выше/ниже, отдать другой, вернуть системе; номера вне очереди
  с причиной.
- **Смена белья у stayover**: каждая N-я ночь — полная уборка
  (stayover_full), по умолчанию каждая 3-я; отель меняет или выключает.
- **Ремонт с телефона** (/fix) для Maintenance: список (срочные и OOO
  сверху), фото проблемы, «Беру», «Начать», «Готово» с фото ремонта,
  вибрация при новой срочной заявке; Maintenance видит свои и ещё никем не
  взятые заявки.
- **Сколько людей завтра** (/staffing): рекомендация по минутам стандартов
  (данные PMS на завтра или оценка по 7 дням); GM утверждает; подсказка —
  у кого меньше всего часов за неделю, включая FOM и других; утверждённые
  видят смену в приложении.
- **Итог дня** — в Отчётах (/reports/daily): графики, списки, xlsx.
- **Помощь другой горничной**: менеджер на странице «Планы» отправляет
  горничную помочь на чужом номере (срочно подготовить). Её свой номер
  ставится на паузу; у неё экран «HELP: помогите Марии в номере 101»,
  «Начать помощь» / «Помощь закончена»; когда номер готов, помощь
  закрывается сама; время помощи идёт в статистику как helping.
- **Тренеры**: менеджер (GM, AGM, OM, RDM, FOM, EHK) назначает тренером на
  день любого сотрудника — менеджера или горничную, — при желании с новым
  сотрудником. Горничная-тренер получает на четверть меньше работы; новичок
  работает рядом и своих номеров не получает, в приложении видит план
  тренера.
- **Оповещение о смене**: когда GM утверждает план, каждый назначенный
  получает сообщение («Вы на смене 09.12 с 08:00»), при изменении времени
  или отмене — тоже. Горничные видят его в приложении (вибрация при
  открытом приложении), менеджеры — под «Notifications» в панели и на
  e-mail.

## 08.12 — общая эффективность команды

- Страница `/stats/team` (кнопка «Team efficiency» на /stats), период выбирается
  встроенным календарём (быстрые кнопки, тап первого и последнего дня, поля дат).
- Один балл 0–100 на день = среднее из частей, где было что мерить: готовые номера,
  скорость к стандарту, качество (без возвратов), готовность к заезду, ремонты,
  номера в продаже (OOO), обслуживание стейоверов (DND), часы без переработки.
- Текущий день не наказывается за незаконченную работу: до конца дня считаются
  только скорость, качество, OOO и часы.
- Сравнение с предыдущим периодом той же длины.

## 08.12 — фото по дате и времени

- Страница «Photos» переделана: все фото отеля одной лентой, по дате и времени съёмки
  (сначала новые или сначала старые), сгруппированы по дням, у каждого — время, тип,
  номер, кто снял.
- Период — тем же календарём, что в статистике. Фильтры: тип (до уборки, после,
  проверка, ремонт, Lost & Found), номер, кто снял. По 60 фото на страницу.
- В ленту попали фото ремонтов и Lost & Found — раньше фото находок нигде нельзя было
  посмотреть. Каждый тип виден только тем, у кого есть право на него (ремонты —
  tickets.view, находки — lostfound.view).

## 08.12 — сети отелей

- У владельца в «Our hotels» можно объединять отели в сеть: название сети, владелец
  сети, контакт. Отель переносится в сеть или обратно в независимые выбором в его
  карточке. Список сгруппирован по сетям, сверху сводная таблица.
- Сеть — только группировка в списке владельца. Она никому не открывает данные.
  Удаление сети не трогает отели — они становятся независимыми.
- Роль регионального менеджера сети — позже, отдельной задачей.

## 08.12 вечер — решения владельца по итогам аудита

1. Откат одного отеля из резервной копии — делать сейчас (остальные отели не трогаются).
2. SCIM (учётные записи из корпоративного каталога сети) — вернуть сейчас.
3. Статистика запоминает выбранный вид (период и фильтры) каждого менеджера; без конструктора.
4. Автоматизация: оставить встроенные правила; после месяца пилота добавить 2–3
   настраиваемых порога по тому, чего не хватило.
5. Итог дня GM — 23:30 по часам отеля по умолчанию (отель меняет в настройках).
6. Ветка pilot-readiness слита в main (eff2779).
7. Домен пуст и готов к новой загрузке: пароль тестового стенда из черновика больше
   нигде не действует.

## 08.12 вечер — конструктор Мико: что вырезано, что оставлено

- Сборка страниц ролей — вырезано (у ролей готовые панели).
- Свои роли с правами-галочками — вырезано (фиксированный каталог ролей).
- План этажа — остаётся сеткой, без картинки.
- Статистика — один стандартный набор для всех отелей; конструктор графиков не
  возвращается. Каждый менеджер видит свой последний период и фильтры (сделано).
- Отчёты по расписанию — добавить (шаблон: каждый день / неделю / месяц, на почту).
- Журнал изменений — добавить откат настроек отеля (стандарты, правила, роли отеля,
  время итога). Работа смены не откатывается.
- Копия настроек в сети — при подключении отеля «настройки как у отеля X»: роли,
  стандарты, правила, время итога. Номера и люди не копируются.
- «Глазами роли» — демо-отель с вымышленными данными и входом под каждой ролью;
  реальные отели владелец не видит.

## Menu: sections with tabs (08.12)

Owner: about forty menu lines were too many. The sidebar now shows up to
ten sections (Today, Rooms, Repairs, Stock, People, Reports, Settings,
Chain, System, Profile); the pages of a section are tabs at the top of the
page (web.NAV_GROUPS). Each role sees only sections with pages it may
open. Phone screens (room checks, repairs) left the menu and open from a
button in their section. Minibar is hidden from the menu for the pilot;
its pages still work by address.

## Miko's draft is out of development for good (owner, 08.12)

Miko's draft is permanently withdrawn from BellmanBoard development. This
cancels every earlier instruction to compare versions or bring functions
back from the draft. For this and every future task the sources are the
current BellmanBoard repository, the approved decisions in this file and
new instructions from the owner. Miko's archives stay where they are, but
are no longer opened to analyse, compare or carry over code, tests,
functions or design. When a requirement is unclear, ask the owner.

## Night of 08.12 -> 09.12 (owner's four tasks)

- **No typed lists.** The day's rooms are a table: a type per room
  (buttons) and DND / guests in / urgent marks; PMS value mapping is rows
  (value -> day type); route checkpoints are separate fields. No textarea
  asks for "101 checkout"-style lines, and no field uses a monospace font.
- **TV board on a second screen.** Rooms -> "Open on a second screen"
  opens the board in its own window; drag it to the TV or monitor, press
  Full screen. It refreshes every 30 s without reloading, says when the
  connection is lost (keeps the last picture), groups rooms by floor,
  marks arrivals and urgent rooms, and dims at night (22:00-06:00 hotel
  time; a button switches it). No sign-in of its own: the window uses the
  manager's session (12 h); when it ends, the board says so.
- **Hotel checks** (System -> Hotel checks). Per hotel: data, connections,
  people and access, backup. Checks only read, through a separate
  read-only connection, so staff never notice them. By hand (one hotel or
  all), and every night at 3:00-5:00 hotel time; a problem e-mails the
  owner and operators. History, a hint per problem, xlsx report.
- **Hotel card** (Our hotels -> a hotel). List with search, filters
  (chain, status, city), marks for contracts ending within 60 days and
  overdue payment. Card: status chain (Connecting -> Test -> Pilot ->
  Live -> Paused -> Switched off) with history; contacts (owner,
  accounting, technical; GM from the GM's account); legal entity, tariff,
  payment status; contract dates, auto-renewal, terms, PDF (in backups);
  e-mail to the owner 60 days before the end; technical passport and live
  numbers; notes; a connection checklist that ticks itself (training by
  hand). Connecting a hotel asks for city, chain, status and the owner's
  contact at once.
- Tests run on a fixed day (Tue 8 Dec 2026, 11:00 Edmonton), so the
  suite gives the same result at any hour: the server's update script
  runs it at night too.

## QA sweep 09.12 (Miko) — fixes

- A non-record row in a PMS export is reported as a problem; the other
  rows still load.
- The schema is migrated once per database file and process (again after
  a restore: new file), not on every connection; anything that escapes a
  request (read-only database, full disk) is answered with a 503 page, not
  a dropped connection.
- The server accepts a queue of 128 waiting connections (morning sign-in
  burst; the default 5 caused resets).
- Uploaded photos lose their metadata (EXIF with GPS, XMP, comments, PNG
  text, WebP EXIF/XMP) before they are stored; the picture data is copied
  untouched.
- Miko's tools are in the repository: tools/qa_full.py, qa_load.py,
  qa_extreme.py, simulate_month.py. Server items (SSH root/password login,
  database file mode) are fixed on the server, not in the code.

## Disk space and self-repair (owner, 09.12)

A button on the site cannot fix a full disk or broken permissions: then
the site itself is down. So: System -> Health shows disk space; e-mail to
the owner, operators and BB_ALERT_EMAILS at 20 % / 10 % free (once a
day per level); a nightly safe clean-up and a "Free up space" button
(old photos by the 7-day rule, technical pre-update copies beyond 5, old
logs, expired sessions, files no record points to; never daily backups
or hotel data); a root watchdog every 5 minutes, separate from the site,
fixes permissions, cleans up under 5 % free and restarts the site after
two failed answers; an outside uptime service alerts the owner even when
the server is off.

## Next block decided 09.12 (owner): mobile, night auditor, manager photos

- **Testing split.** Claude writes only small, targeted tests for what it
  changes. Full-system, load, extreme and security testing is Miko's.
  Claude lists the tests each change needs in docs/TESTS-FOR-MIKO.md;
  Miko writes and runs them and reports findings.
- **Night auditor** (new hotel role, reports to the FOM): a night-audit
  checklist (close the day point by point, marks, notes into the shift
  handover) and night work: guest requests, repair tickets, incidents,
  lost & found, rounds.
- **Manager photos.**
  1. The 25 % inspection: the manager takes photos on the phone and
     confirms; without the confirmation the room is not ready for sale
     (existing rule), now with photos.
  2. Photo remark while walking the hotel: photo + comment + "send to"
     (a person on shift or a team). It becomes a task with control:
     maintenance -> a repair ticket; a housekeeper -> "redo" in her list.
     The assignee and the assignee's manager get a notification with the
     photo and comment; the assignee marks it fixed with a photo; the
     sender and the manager see the status.
- **Mobile interfaces**, first: managers (GM ... FOM, Executive
  Housekeeper, supervisors: board, 25 % checks with photos, photo
  remarks, tickets, notifications), night auditor, front desk / guest
  service (guest requests, room status), owner (hotels, card, system
  state).

## Next block built (10.12): night auditor, manager photos, phone screens

- **Night Auditor** (`NIGHT_AUDITOR`, reports to the FOM; enabled per
  hotel like every role). Rights: rooms and room status, DND, guest
  requests (all), repair tickets (see, create), incidents, lost & found,
  rounds, day log, handover, announcements, alerts, night audit. No
  staff, statistics, settings, payroll or timers.
- **Night audit** (`/m/audit` on the phone, `/night-audit` in the panel,
  menu Today). The hotel's checklist (ten standard points; the GM, AGM,
  OM switch points off and add their own). Each point: Done / Problem
  (note required) / Not needed tonight. The audit belongs to the
  business date: before noon hotel time that is yesterday, so an audit
  at 02:00 closes yesterday and survives midnight and restarts. Closing
  needs every point marked; it writes a summary, every problem and the
  auditor's note into the morning's handover and notifies the FOM (the
  next enabled superior if there is none). Who does it: Night Auditor,
  FOM, Front Office Supervisor (and RDM, AGM, OM, GM).
- **25 % check with photos**: already enforced (a picked room is not
  ready for sale until a manager checks it with at least one photo); it
  now has a tile with the count on the phone home screen.
- **Photo remarks** (`/m/remark`; list `/m/remarks`; panel `/remarks`).
  Photo + comment + room (optional) + "send to": a team (Maintenance,
  Housekeeping supervisors, Front desk) or a person of this hotel
  (housekeepers only while on shift). Sent by GM ... FOM, EHK, HKS, FOS,
  GSM, GSS (`remarks.send`).
  - to Maintenance -> a repair ticket with its own copy of the photo,
    assigned when sent to one technician; closing the ticket needs a
    photo of the repair and fixes the remark;
  - to a housekeeper with a room -> the room goes back to her list,
    first (not ready for sale again, PMS told "dirty"); she sees "Redo
    room N: comment"; finishing the room again fixes the remark (her
    "after" photos are the proof);
  - otherwise -> a task the person (or anyone in the team) marks Fixed
    with a photo, also from the housekeeper app.
  The assignee and the assignee's manager get a notification (and an
  e-mail when they have one) with the comment and a link to the photo;
  the sender and the assignee's manager get "Fixed by ...". Remark
  photos are kept while the remark is open and 7 days after it is fixed.
- **Phone screens** (`/m`). A phone signing in lands there (managers,
  night auditor, front desk, owner; housekeepers and Maintenance keep
  their apps); the panel has a "Phone view" button and the phone a "Full
  panel" one. Home tiles by right: rooms, room checks, night audit,
  photo remark, remarks, repairs, guest requests, notifications; owner:
  hotels (status, contract and payment marks, last check), short hotel
  card with contacts, system state. Room screen: status, housekeeper,
  DND / guests still in / urgent, and links to a remark, ticket or
  guest request for that room. Incidents, lost & found, rounds and
  handover open their full pages for now.
- No monospace font anywhere any more (phone screens and panel styles).

## Photo remarks: any place, any department (owner, 09.12 evening)

- "Where": a room, a public-area zone (the hotel's own list from
  Housekeeping set-up), Laundry, Storage / stock room, Back of house,
  Kitchen / restaurant, Outside / parking, or Other place; plus an
  optional "where exactly" text. Stored as the room or as the place text.
- "Send to" departments (shown only when they have people): Maintenance,
  Housekeeping (EHK, HKS), Public areas and Laundry (the housekeepers on
  shift doing that work right now), Stock and supplies (EHK, RDM), Front
  desk (FOM, FOS, Night Auditor), Guest service (GSM, GSS), Management
  (GM, AGM, OM); or any one person of the hotel (housekeepers with what
  they are doing now: rooms, laundry, public areas).
- A housekeeper on public areas or laundry sees the remarks of that
  department in her app and closes them with a photo.

## No two-factor sign-in (owner, 09.12)

Two-factor sign-in is removed from the product for every role (Owner,
Operator, GM included) and on every site: login and password only. The
SMS-code plan is cancelled. Old keys are forgotten by migration 14; the
`BB_REQUIRE_2FA` switch no longer exists. A chain that demands stronger
sign-in uses its own company accounts through SSO (already built), where
its own two-factor applies. Lockout after failed passwords stays.

## Owner's remarks after the first look (09.12 evening) — built

1. **Phones: nothing scrolls sideways**, on any page, for any role. Tables
   become cards (each value with its column name; the room board as
   compact cards), buttons and forms wrap, the less used room actions sit
   under "More". Checked automatically at iPhone width on every page.
2. **Top of the panel on a phone**: one slim bar — the logo (home), the
   hotel name, the bell with the count, the initial (Account: messages,
   language, phone view, full panel, profile, sign out). Sections are in
   a bottom bar (four + "More" with all sections).
3. **Logo = home** of the role's workspace, on every screen (board for
   managers, shift for housekeepers, repairs for maintenance, hotels for
   the owner, system for the operator).
4. **Housekeepers' photos easy to find**: tap a room on the board (panel
   or phone) to see its before / after / check photos with who and when;
   "Photos" is its own section; phone screen "Photos" by day, room and
   housekeeper.
5. **Guest requests reach the doer**: "Send to" a department or a person
   (housekeepers on shift too). A housekeeper gets a Done task in her
   app; Maintenance gets a ticket that closes the request; assignee and
   manager are notified, the writer is told when done. Deadline per hotel
   (20 min by default); one alert when late. The Front Office Supervisor
   can close requests.
6. **Housekeeper statistics**: average per room type against the
   standard (was there; now in the menu as Reports → Housekeepers), useful
   time of the shift, time between rooms, breaks, the longest pauses with
   the rooms around them; an alert to the supervisors when a pause
   between rooms passes the hotel's limit (20 min by default, 0 = off).
7. **Reports → Operations**: ready by check-in and time to ready (from the
   guest leaving when marked, else from the start of cleaning), first-pass
   checks, remarks by department, repeat rooms, repair time per
   technician, out-of-order room-nights and lost revenue (average room
   rate set by the hotel), planned maintenance on time (closed within 3
   days), rooms per hour, cleaning cost per occupied room, overtime, late
   starts, DND rooms not serviced, supply use per occupied room,
   tomorrow's housekeepers. No guest-request statistics (owner).
8. **Stock for the managers who keep it full**: below-par alert (once),
   purchase list (Excel / e-mail), suppliers and orders (received adds to
   stock), stock count with booked differences, requests from the floors
   ("Running low" in the housekeeper app and on any phone), item history
   and use, phone screen "Stock". New role **Storekeeper / Purchasing**
   (reports to the Executive Housekeeper; stock only). Stock team:
   Storekeeper, Executive Housekeeper, Rooms Division Manager.

## Next tasks from the owner (09.12 evening) — TO DO

1. **Connect a hotel = own tab, step by step, owner only**: hotel data →
   room stock (buildings, floors per building, rooms per floor, numbering
   pattern incl. building letter, room types, preview, add/remove single
   rooms) → PMS connection (preset, source, sample file, preview, switch
   on) → roles → GM invite. Room stock and PMS settings become owner-only
   (remove roomstock.manage and pms.manage from GM/AGM/OM; edit later from
   the hotel card). Managers still upload the day file on Day when the
   PMS source is a manual file. Bug: browser autofill puts the login into
   "Address or folder" and a password into "Authorization header" —
   autocomplete off on those fields. **Autofill bug built (Miko,
   09.12):** the PMS connection form and the write-back form in
   `adminpages._pms_block` now carry `autocomplete="off"`, the
   "Address or folder" field too, and the "Authorization header"
   password field uses `autocomplete="new-password"`, so browsers no
   longer drop the sign-in into the PMS fields. Covered by
   `tests/test_owner_0912b.py`. **Owner-only part built (Miko,
   09.12):** `roomstock.manage` and `pms.manage` are gone from the
   GM-derived roles (GM/AGM/OM, vacation deputy included); the Owner
   reaches the room stock and the PMS connection through
   `hotels.manage` on the hotel card (`/admin/rooms`, the PMS block in
   the card's Settings). The PMS block left the hotel's Settings page,
   the `/room-stock` POST routes are gone (the GET address stays
   registered under the Owner's cap so hotel staff get a refusal), and
   `pms.save_connection`/`save_writeback` check `hotels.manage` in the
   service layer. Managers still upload the day file on Day
   (`pms.upload` needs only `day.manage`). Covered by
   `tests/test_owner_0912b.py`. **Wizard built (Miko, 09.12):** a
   new module `connectpages.py` gives the Owner a "Connect a hotel"
   tab (`/admin/connect`, cap `hotels.manage`) with five steps --
   hotel data (name, city, planned rooms, time zone, chain, status,
   owner's contact) → room stock (the same builder as `/admin/rooms`,
   extracted to `adminpages._stock_body` and re-based to
   `/admin/connect/rooms`: buildings, floors, numbering pattern with
   prefix, room types, preview, add/remove single rooms) → PMS
   connection (the hotel card's `_pms_block`: preset, source, sample
   file preview, switch on) → roles (`services.set_hotel_role_enabled`
   toggles; GM always on) → GM invite (`auth.create_account` with a
   random temporary password plus a password-reset link queued by
   e-mail, the `act_forgot` pattern), ending on a summary screen that
   links to the hotel's card. Every step reuses the card's service
   functions, so wizard and card cannot drift apart. Covered by
   `tests/test_owner_0912b.py` (end-to-end wizard run and owner-only
   access).
2. **Audit log readable**: one line per event in plain words ("20:13 ·
   Rodion (Owner) ran the check of Audit Test Hotel"), owner's local time,
   grouped by day, icon/colour per kind (sign-in, staff, settings, checks,
   deletions, failed sign-ins in red), IP/details on tap, dropdown filters
   (person, hotel, kind, period), "Important only". **Built (Miko,
   09.12):** `opsconsole.audit_kind` classifies every action (sign-in
   blue →, failed sign-in red ✕, staff green ✎, settings gold ⚙,
   checks violet ✓, deletions red ✕, other grey), `audit_sentence`
   holds a plain-words template per known action (with a humanised
   fallback), and `audit_line` renders "HH:MM · Name (Role) sentence"
   in the hotel's local time, resolving the hotel name from the
   target for platform actions. The operator audit page groups lines
   by day, hides IP/target/detail behind a Details tap, and filters
   by person, hotel, kind and period dropdowns plus an "Important
   only" tick (failed sign-ins, deletions and staff changes).
   `audit_search` grew actor_id/kind/important/since parameters.
   Covered by `tests/test_owner_0912b.py`.
3. **Desktop: remove "Room checks on the phone" / "Repairs on the phone"**
   buttons (phone version unchanged). **Built (Miko, 09.12):** the
   `PHONE_LINKS` buttons are gone from the desktop section tabs
   (`web.section_tabs`); the `/inspect` and `/fix` phone screens
   themselves are unchanged and still open for the roles that hold
   them. Covered by `tests/test_owner_0912b.py`.
4. **Personal tab per housekeeper** (tabs with names on Reports →
   Housekeepers): each day's shift as one coloured bar (cleaning green;
   helping/laundry/areas blue; between rooms yellow, long pauses red;
   breaks grey) with totals ("of 8 h: cleaning 5 h 10, between rooms
   1 h 35, break 30, useful 70 %"), hover = room / pause; period average,
   useful-time trend, team comparison; speed by room type vs standard,
   fastest/slowest room; longest pauses; returns and remarks. GM/AGM/OM.
   **Built (Miko, 09.12 late):** name tabs (`pages._person_tabs`, each
   housekeeper in her own colour) now sit on Reports → Housekeepers
   and on the personal tab itself; the Housekeepers page keeps one
   compact seven-column table (the fifteen-column one and its five
   bar blocks are gone). The personal tab gained the day bar:
   `insights.person_day_bars` cuts each shift into segments (cleaning
   with the room number, help/laundry/areas blue, between rooms
   yellow, pauses at the hotel's alert limit red, an interrupted
   clean violet, breaks grey; an unclosed shift ends at the
   statistics cap), rendered as one `.daybar` per day with the room
   or pause on hover and the day in one line of text ("of 8 h:
   cleaning …, between rooms …, break …, useful … %"), plus the
   useful-time trend line over the bars. The Other card now also
   carries the fastest and slowest room of the period and the
   remarks assigned to her (open ones counted). Covered by
   `tests/test_owner_0912b.py`.
5. **Maintenance statistics** (team page + personal tab): closed / in
   progress / not taken; time to take and to close (urgent and OOO apart);
   shift bar (tickets, PM, rounds, idle) — needs Start/End Shift on /fix;
   repeat failures within 30 days, closed without a repair photo, remarks;
   OOO room-nights while the ticket was his; PM on time.
   **Built (Miko, 09.12 late):** `/fix` gained Start/End Shift
   (`services.start_fix_shift`/`end_fix_shift` — a `shifts` row with
   activity 'repairs', the housekeepers' table; housekeeper
   statistics filter by role and are untouched). Time to take is
   exact now: migration 19 adds `tickets.taken_at`, stamped by
   `claim_ticket` (before this, taking a ticket left only a day-log
   line). `insights.tech_stats` gives the team page
   `/stats/maintenance` (closed, in progress, not taken and repeat
   failures on top; per technician: closed, in progress, time to
   take, time to close, closed without a repair photo, remarks, PM
   on time) and the personal tab `/stats/tech/<id>` (urgent and
   out-of-order close times apart, out-of-order room-nights while
   the ticket was his, remarks with the open count, repeat
   failures), and `insights.tech_day_bars` cuts each repairs shift
   into repairs / planned maintenance / idle minutes (ticket time
   runs from taking to closing, inside the shift) with the rounds
   counted — a round has no duration of its own, so it is a count in
   the day's line, never invented minutes. The Operations page links
   to the team page from Repairs. Covered by
   `tests/test_owner_0912b.py`.
6. **Statistics redesign**: 4–6 key numbers on top with colour and ▲▼ vs
   previous period; one compact ranking table instead of many identical
   bar blocks; no horizontal scroll on desktop either (6–7 columns, the
   rest in the personal tab); human numbers ("5 h 17 min", "2.1 rooms per
   hour"); one-line meaning per block. **Colour system** everywhere:
   green good, yellow attention, red action needed, blue in progress,
   violet checks/remarks, grey breaks/inactive; colour on the values;
   a colour per person in charts; legend; "Needs attention" strip on top.
   **Data bugs seen on the test site**: avg clean 0.0 and 0 % within
   standard for most housekeepers (sessions without times? show "no data",
   not 0); rooms per hour 0.29 with 176–196 h a month (shifts not closed?);
   useful time shown for one person only (3 %); pause "317 min WW-2 →
   WW-2" is an interrupted clean of the same room — show as "clean
   interrupted", not a pause. **Data bugs built (Miko, 09.12):** the
   causes were in the counting, not the data. Averages in
   `stats.housekeeper_stats`, `per_person`, `room_stats`,
   `person_days` and `metric_values` now run over the cleans that
   carry a finished session of that person ("timed cleans"); a room
   marked cleaned without one still counts as a clean but no longer
   drags the average and the within-standard share to 0.0, and with no
   timed cleans at all the figures are None — the pages and the report
   generator show "no data", never 0.0. Worked time goes through the
   new `stats.shift_end`/`worked_minutes`: a shift nobody closed stops
   where the hotel's own idle rule would have closed it (last activity
   once the idle-close time has passed; at most the planned shift
   length without an activity stamp), so one forgotten End Shift no
   longer adds hundreds of hours, and rooms-per-hour and useful time
   are real for everyone. In `insights.efficiency` a gap that ends at
   the same room it started after is flagged `interrupted` — shown as
   "clean interrupted", kept out of the pause totals. Covered by
   `tests/test_owner_0912b.py`. **Redesign built (Miko, 09.12
   late):** `/stats` opens with six key figures (rooms cleaned,
   average clean, within standard, rooms per hour, useful time,
   returned rooms), each coloured by the colour system and carrying
   a ▲/▼ delta against the previous equal-length period
   (`pages._prev_period`/`_delta`); a "Needs attention" strip lists
   what needs a look (sent-back rooms, late check-ins, low
   within-standard share, missed spot checks, a growing repair
   backlog); the many per-employee blocks became one **Rating**
   table of seven columns (employee in their own colour, cleans,
   cleaning time as "5 h 17 min", average clean, within standard,
   rooms per hour, useful) with the colour legend under it — helping,
   laundry and areas detail moved to the personal tab. The colour
   system lives in `web._EXTRA_CSS` (`.c-good/.c-warn/.c-bad/
   .c-info/.c-violet/.c-grey`, `.attn`, `.legend`) and is applied on
   the team page (coloured KPIs; the by-day table is seven columns —
   out-of-order and DND moved up into the charts) and on the
   Operations page (readiness and quality KPIs). Covered by
   `tests/test_owner_0912b.py`.
7. **Report templates**: list "My templates" on top of Reports, each kept
   for good with "Generate" + period (today, yesterday, week, month,
   custom) → finished xlsx + e-mail; "no data" rows highlighted; last
   reports per template; rename, replace sample, **delete** (with
   confirmation; past reports stay; logged), roles, schedule; the upload
   form folded at the bottom ("Add a template"). **Built (Miko,
   09.12):** Reports now opens with "My templates"; each template card
   carries Generate with a period choice (today, yesterday, this week,
   this month, custom dates), its last three reports with the no-data
   rows counted on an amber pill (green when every row filled) and a
   download link, the role assignment and row mapping as before, plus
   a care drawer: rename, replace sample (the layout is re-learned,
   name/roles/history stay), a schedule (off / daily / weekly /
   monthly) and delete behind a confirmation tick. Deletion is soft
   (migration 18 adds `deleted_at`, `schedule`, `schedule_slot`):
   the template leaves every list, past reports stay downloadable,
   and the deletion is written to the audit log
   (`report_template_deleted`). A new scheduler job
   `report_schedules` generates a due template for the period that
   just ended, as its creator, and sends it up the pyramid (the
   e-mail delivery); the slot key stored on the template makes it
   idempotent. The upload form is folded at the bottom under "Add a
   template". Covered by `tests/test_owner_0912b.py`.
8. Cleaning standards in Settings stay as they are.

Weekly usage limit was nearly used up on 09.12; continue after it resets.

## Owner's remarks 09.12 late evening

The owner looked at the connect-a-hotel wizard and the audit log
himself and sent remarks (his words, shortened): the room stock step
"has rooms, but it does not say how the numbering should run, there
is no split into buildings, no split into floors — it just offers to
type the number of rooms"; "there is no hierarchy constructor, no way
to set who reports to whom"; housekeepers "cannot write their own
remarks, cannot make maintenance requests, cannot direct into help,
cannot assign a trainer"; and about the audit log: "why would I, as
the owner, see a log that a housekeeper signed in at some hotel? I
need logs of updates, errors, tests, the work and the state of the
system — the service level, not who signed in or changed a password
inside a hotel." Each remark was checked against the code first;
what was really missing was built, what already existed is recorded
as found.

A. **Room stock in the wizard (remark: only a room count).** Found:
the builder itself was complete all along — `services.
plan_room_numbers` builds one building at a time (floors from–to,
rooms per floor, three numbering patterns, a prefix, a start number),
with a per-floor preview, single-room add and delete — but the step
opened with the "Total rooms in the hotel" form, so the page read as
"just type how many rooms", and nothing on the builder said that the
prefix is the building letter or how a pattern makes its numbers.
**Built (Miko, 09.12 late):** in `adminpages._stock_body` (shared by
the wizard step and the hotel card) the builder now leads the page
with a subtitle spelling the structure out (buildings → floors →
rooms), the field is "Numbering pattern" with a line on how numbers
are made, the prefix is "Building letter" with the A101 example, the
preview is titled by building, and the planned-total form moved to
the bottom of the Summary card, labelled as a check figure, not
rooms. Covered by `tests/test_owner_0912b.py`.

B. **Hierarchy constructor (remark: only the hard pyramid).** Found:
`roles.SUPERIOR` was the only reporting map, the same for every
hotel. **Built (Miko, 09.12 late):** the pyramid stays the default,
and each hotel can redraw its own lines — a new `hotel_superiors`
table holds per-hotel overrides (role → superior role, or "nobody
above"), `roles.superior_chain` takes the hotel's overrides, and all
four consumers (remarks managers, long-pause alerts, night audit,
report delivery) read the hotel's map through
`services.hotel_superiors`. `services.set_hotel_superiors` validates
(other role of the same hotel, no circles; the Owner for any hotel,
a hotel manager with `settings.manage` for his own only). The
constructor itself is one fragment (`adminpages._hierarchy_body`):
a "Reports to" select per role — default, another role, nobody —
shown in the hotel's Settings, on the Owner's hotel card and in
step 4 of the connect wizard. The General Manager stays the top and
is not listed. Covered by `tests/test_owner_0912b.py`.

C. **Housekeepers' doors (remark: no notes, no maintenance
requests, no asking for help, no trainer).** Found, checked one by
one: (1) **notes — missing**: a housekeeper's caps are only
`hk.work`; `remarks.create` needs `remarks.send` and a photo.
(2) **maintenance requests — present but hard to reach**:
`/hk/problem` created a real ticket, but only from the room screen
and only with a photo. (3) **asking for help — missing**: help
existed only manager-side (`hk.send_help` from Plans); the
housekeeper could only *be* the help. (4) **trainer — present**:
`hk.set_training` (cap `training.manage`) with the Plans → Training
page; the pair sees the day on their home screens; the trainee's
cleans count at `TRAINER_SHARE`. **Built (Miko, 09.12 late):**
`hk.report_note` — her note lands as a housekeeping-team remark
(photo welcome, never required; her current room attached when she
writes from it) and her managers are notified; new phone page
`/hk/note` and a "Write a note" row in More Actions.
`hk.report_problem` — words alone are a request now (only a fully
empty report is refused; the old photo-required test was updated to
the new rule), and More Actions links "Report a problem" so laundry
and areas shifts reach it too. `hk.request_help` — an "Ask for help"
button on her room screen; her managers are notified once per room
and answer from Plans with the existing send-help. No clocks on any
of her screens, as always. Covered by
`tests/test_owner_0912b.py` and `tests/test_housekeeping.py`.

D. **The Owner's journal is the service's (remark: why would the
Owner read that a housekeeper signed in?).** Found: `/operator/audit`
listed every `audit_log` row — sign-ins, password changes, staff
events — filtered by person and hotel; the system's own story
(job_runs states, the error log) lived only as current-state cards
on the System page, and starts/updates were not recorded anywhere.
**Built (Miko, 09.12 late):** the page is now the **Service
journal**. `opsconsole.service_events` returns only service-level
events in six kinds — Updates, Errors, Tests and checks, Backups,
System, Platform — with period and important-only filters; the
person and hotel filters are gone, and hotel staff activity no
longer appears (the full `audit_log`, `audit_search` and the
readable sentences stay untouched for the per-hotel support view,
where that detail belongs). New sources, written by the system
itself via `opsconsole.system_event`, kept rare on purpose: the
service start with its version (`web.serve` — every deploy restarts
the service, so an update shows as a start line), a background job
failing and the same job healthy again (`scheduler._mark` records
the turn, never every tick), and the daily backup, its restore
check and the nightly clean-up landing well. Sentences stay human:
"The service started — version 2.0.0", "A background job failed —
mail — SMTP down". Covered by `tests/test_owner_0912b.py`.

## Owner remark 10.12 — a visible Back button everywhere

The owner could not find a way back on the phone or on the Owner's
pages. **Built (Miko, 10.12; Issue #3):** every non-home screen now
carries a way back. The owner then clarified that the phone shells'
existing bare chevron is fine as it is, so `/hk`, `/m`, `/inspect` and
`/fix` keep that exact arrow, CSS and place; only the missing screens
gained it. The desktop and platform panel, which had no arrow pattern,
put a quiet **← Back** link (French: Retour) in the panel's ordinary
small-button style above the page title. The destination is a deterministic
parent, never browser history: a detail returns to its list, a child
section to its section, the connect-a-hotel wizard to its previous
step, and other pages to the account's own home. In the housekeeper
app the room, training, laundry, public-area and break screens return
to her plan/queue by an ordinary link, so a clean in progress and the
open shift are untouched and she can go straight back to the room.
Shell homes have no Back button; the TV board keeps its explicit Exit
to Rooms, and the forced first-password screen stays without an exit
until the password is chosen. Covered by `tests/test_back_buttons.py`.

**Notifications, not Messages (owner remark, 10.12 morning).** The
phone Account screen called a person's one-way notification box
"Messages", although nobody can answer there and the separate
announcement feed already has its own name. The Account row, the
housekeeper's More Actions row and every title or empty state of that
box now say **Notifications**; **Announcements** remains only the
announcement feed. Routes and tables did not change.

**A floor-plan room opens its repairs (owner remark, 10.12 morning).**
Every Floor plan tile is now a link to the room card, not a dead block.
The tile names the room in the stock plus the date being looked at
(`/rooms/card/<room>?date=...`, with the same phone card), so a room
with no task that day opens usefully instead of having no address; the
board's existing day-room addresses still work. The panel and phone
room pages show every open repair ticket the account may already see
and the last seven days of closed ones: description, priority and
triage, status, reporter, assignee, the real notes attached by a photo
remark or guest request, and the ticket's photos. A ticket opens its
full working page where the role has one. Record visibility is the
ticket list's own rule -- a technician sees his own and unassigned
work, not a colleague's, and a role without `tickets.view` gets no
section. Cleaning photos stay behind `photos.view`; ticket photos stay
under `tickets.view`, as in `/fix`, because Maintenance has no
`photos.view` and must see what is broken.

**Maintenance starts on the phone grid (owner decision, 10.12
morning: "the main grid, sign-in goes there as well").** The phone
exception that sent Maintenance straight to `/fix` is gone: sign-in,
the BB logo and Account land him on `/m`, with Rooms, Repairs, Stock,
Remarks, Notifications and the full pages his role allows. His Repairs
card opens `/fix` -- shift, take a ticket, done with a photo -- never
the managers' list, and `/fix` now has the ordinary chevron back to the
grid. Desktop is unchanged: Maintenance still lands on `/fix`, and a
housekeeper still lands on `/hk` everywhere. Covered by
`tests/test_room_tickets_home.py`.

**The logo is the page after sign-in (owner, 10.12 07:55).** On every
role, tapping BB goes to the main page that appears after that worker
signs in on that device. Sign-in, an already-signed-in `/login` and
every rendered logo go through `/`; only root chooses the landing page
from the account and the device. A phone therefore never gets a
desktop home from the panel logo. `tests/test_logo_home.py` walks all
17 roles with phone and desktop user agents and opens every landing.

## Owner decision 10.12 — real Web Push, asked once

**Built (Miko, 10.12).** The app asks about notifications only once on
a device: one card, Turn on / Not now, the system prompt inside the
person's tap, and the asked flag is written whatever they choose.
After that there is only the manual switch in Account/Profile for that
device; the dead Allow notifications button is gone. On an iPhone in
an ordinary Safari tab there is no dead control, only the existing Add
to Home Screen tip; the installed app gets the ordinary card.

The project stays standard-library only. A push therefore carries no
payload: the server signs a VAPID token (hand-written P-256 ES256 with
RFC 6979 deterministic nonces, pinned to published vectors), the push
service wakes the service worker, and the worker reads the signed-in
person's newest unread notification from BellmanBoard. No hotel text
goes to Apple, Google or Mozilla and no AES-GCM had to be invented.
The VAPID private key is generated once into the server database's
`schema_meta` (or supplied by environment), never git. Devices live in
`push_subscriptions`; `services.notify`, the one notification point,
queues `push_outbox` in the same transaction and a background loop
sends after the commit, deleting 404/410 devices and retrying 429/5xx.
The open-app poller keeps its beep and vibration; poller and push use
the same notification tag, so they replace rather than stack. Direct
poller alerts that had no inbox line -- an urgent repair, a ticket
handed to a technician, an urgent room, sent help and a room waiting
for its checker -- now call that same `services.notify`, not a second
event list.

The first entry asks on a desktop too, not only on a phone: a hotel
account's own desktop landing -- Rooms for most, Supplies for the
storekeeper, the checklist for the night auditor -- carries the same
hidden card, the same asked flag per account and the same push script,
and the CSP lets that one page run it only for the account whose
landing it is. The same page opened by anybody else, and every other
panel page, still runs no script; a housekeeper and a technician land
in their phone shells, which had the card already, and the platform
has no hotel notifications. Where PushManager does not exist the card
stays hidden, so there is no dead button.

**The night auditor's checklist is his main page (owner, 10.12: "the
night auditor's checklist is his main page, the one he sees when he
signs in").** Signing in, the root and the BB logo land a Night
Auditor on the checklist itself -- `/m/audit` on a phone,
`/night-audit` on a desktop -- never on the grid or on Rooms, and as a
home screen it has no arrow back. It is not a trap: the phone checklist
leads to All sections (the grid with his rooms, repairs, guest
requests and the rest), the panel keeps its side menu, and his account
screen comes back to the checklist. The desktop page stopped being a
table pointing at the phone: it is the same working checklist, with
the same start, the same Done / Problem / Not needed per point and the
same closing into the morning handover, history and the hotel's own
points below it. And the checklist reads as a checklist before it is
started (owner remark, 10.12): every point carries an empty, inactive
box and a **Required** mark, with the rule said out loud -- the audit
cannot be closed until each point is marked. The box ticks when the
point is marked but is never a control itself, so a problem still
needs its note and closing still refuses unmarked points. Everybody
else who may perform the audit (the FOM when the hotel has no night
auditor, the managers above her) keeps it as a section with the way
back; no rights changed. Covered by `tests/test_night_audit_home.py`
and the role matrix in `tests/test_logo_home.py`.

## Owner decision 10.12 — the day's reports build themselves

**Built (Miko, 10.12).** "This group has no report generator, neither
on the phone nor on the desktop" (Rooms Division and Front Office
Managers, the Executive Housekeeper, the supervisors, guest service,
the Room Checker, the technicians, the Storekeeper, the Night
Auditor); "reports must be gathered by themselves from the data that
piled up during the day and sent up the hierarchy and to this group"
(the GM, the Assistant GM and the Operations Manager); "he assigns
them a report template and they fill themselves in".

One mechanism, not two. Every minute the scheduler looks at each
hotel: a closed night audit builds the business date it closed, and
without an audit the day is built at the hotel's fallback time the
next morning (06:00 unless the hotel sets another in Settings, beside
the GM summary time). An audit closed after the fallback rebuilds the
same day in the same runs and sends one "updated" digest; a plain
rebuild that adds no role disturbs nobody. The last 31 days catch up
a few cycles per tick, a normal day is built even when it is empty,
and history backfills itself behind that: up to 90 past days, never
before the hotel existed, only days that hold data, in small chunks,
without a notification per day and without an unread pile -- one word
to the GM contour when the archive is ready.

Six department reports -- housekeeping, front office, maintenance,
stock, inspections, night audit -- from the real data only. A state
is the state at the end of the period (a ticket closed today does not
change last week's report; the template metric that counted "open
right now" and the incidents that counted by the UTC date were fixed
the same way), an average is over measured rows and carries its n,
the board is called the board (real check-ins are not recorded and
are not invented), quantities of different units are never added
together, below-par at the end of a past day is counted back through
the movements, and a period older than the 7 days photos are kept
has no photo count rather than a false zero. A template with assigned
roles fills itself daily, plus its weekly run on a Sunday and its
monthly run on the month's last day when a schedule is set; it is
filled as the system, so a deactivated creator stops nothing, and
the old scheduler's run for a period is adopted instead of
duplicated. Manual Generate and Send live on, and anybody of a
department's audience can make its report for a free period of up to
366 days.

The audience is computed, never a list in the code: the department's
enabled participants, the reporting chains of its anchor and
participants in the hotel's own constructor (a disabled step is
skipped, the Rooms Division Manager is in every rooms chain of the
default pyramid), the enabled GM contour and the GM's vacation
deputy. Housekeepers and the platform receive no hotel reports; the
GM's 23:30 daily summary stays the managers' contour and is not
shown to the line roles. `reports.archive` is the new right every
other hotel role holds; `reports.view` keeps its old meaning.

What a reader sees is cut once, for the phone, the desktop and the
downloaded file alike: no time anywhere without `timers.view` (the
Housekeeping Supervisor's template loses its average-clean row in
the xlsx too, and an old run whose rows cannot be identified never
shows time silently), a technician's ticket lists are his own and
the unassigned ones while the aggregates stay whole, detail lists
need the department's own right with a person's own rows always
theirs, and other people's lines go only to the computed manager
level above the department. A standard report has no stored file:
the xlsx is made on the fly from the cut snapshot.

The phone grid gains a Reports tile with the number new for that
person (the Night Auditor reaches it through All sections from his
checklist home); /m/reports and the top of /reports are the same
archive with a date and department filter and pagination -- kept for
good, no 200-run ceiling -- and opening a report marks it read for
that person only. One digest notification per person per cycle,
through the one notification point, in the person's own language.
Schema 21 rebuilds report_runs and report_deliveries (slots, system
runs, one delivery per run and role) and adds report_days and
report_reads. Covered by `tests/test_daily_reports.py`.

## Owner decision 10.12 — the test hotel lives

**Built (Miko, 10.12).** "Seed a test month for everybody, so the
desktop and the phone show live data, people on shift, who is doing
what. An imitation of a working day must run, and everybody must have
reports. Invent them yourself and add them for every role reports are
meant for. It is a test hotel, after all."

One engine (`bellmanboard/demosim.py`) for the month and the day. A
day is a deterministic plan stored on first touch -- the board the
PMS would send, the crew in rotation, the staff shifts, the fixed
department events -- plus the housekeeping, checking and guest
-request flows, which advance from the database state itself. Living
a day up to a moment applies, in time order, everything due by then
and nothing after it, through the app's own service calls at each
step's own moment on a thread-local clock (`clock.at`, so the
scheduler never drags a request thread into the past). The queues
still decide who cleans what; a clean takes the hotel's standard for
the kind turned by the person's steady speed, checks send rooms back
sometimes, DND doors are walked past and lifted at two, urgent rooms
get a second pair of hands, tickets, planned maintenance and rooms
out of order take their days, stock is used, ordered twice a week and
counted, the night auditor rounds and closes the audit at 02:20 --
and the reports job then builds the day by itself. Fixed events carry
markers and the flows are state transitions, so a repeated tick, a
restarted seed or a server that slept all land in the same place
without a duplicate, and no completed thing is ever in the future.

The guard has no demo flag to lean on, so it is the name: the id must
be named AND the hotel must be called "Audit Test Hotel" letter for
letter, the live day additionally wants its `demo_sim` row switched
on, and a stray enabled row on a real hotel is a no-op in the
scheduler. Accounts, passwords, roles and rooms are read, never
changed; a role nobody holds is reported, not invented. Nothing
leaves the app: the simulation runs under
`services.suppress_external` -- the bell, never mail, Web Push,
webhooks or a PMS write-back -- and alerts its own late requests
inside that thread before the scheduler's round.

Seeding (`tools/demo_hotel.py`, inventory and dry-run first, a long
confirmation flag, a backup before it) rebuilds the test hotel's
operational history clean the first time rather than stitching a
month onto the November housekeeping-only history; catalogues,
standards, settings and a person's own templates stay, an empty
shelf is filled once. Again the same day it makes nothing new; later
it adds only the days not yet lived. Photos are small drawn rooms
that really render, and the 7-day rule takes the old ones. The
month's reports are the product's own cycle in backfill mode, and
the GM of the test hotel has twelve templates -- the executive brief
for the GM contour, rooms division, front office, the front desk,
guest service and its supervisor, housekeeping and people, the
supervisor's shift and rooms written without time, checks and
returns, maintenance, stock and orders, the night and its problems
-- from real catalogue metrics only; the catalogue grew the
departments it lacked (checked rooms, late requests, below par and
out of order at the end of the period, planned maintenance, rounds,
night problems), under the department reports' own end-of-period
rules. In the test hotel's story the templates were made when the
month began, or the backfill would rightly refuse their first days.

The living day is a scheduler job (`demo_sim`, in the job journal),
not a cron: it rides the push, and `tools/demo_hotel.py disable` is
the whole off switch. In the day people are in rooms with running
timers; at night there is an honest night shift and tomorrow's
approved staffing, not staged bustle. Covered by
`tests/test_demo_sim.py`.

## Live check 10.12 — the logo on every landing, a day that works

Two findings of the live check after the package deploy, fixed the
same day. The owner's logo rule has no exceptions left: Maintenance
on a desktop lands on Repairs, so Repairs is his home there -- the
BB logo to /, no back chevron, and a quiet All sections button so
the logo never locks him in; on a phone his home is the grid and
Repairs keeps the existing chevron, as it does for a manager on
either device. Every state of the housekeeper's /hk is her home
(no shift, next room, cleaning, no room right now, a break, all
done, laundry, areas), so every one carries the logo; the plan is
an ordinary button and the sections under /hk keep their arrow.

The test hotel's morning stood idle at 10:10 with nine rooms
pending: uniform random departure minutes until half past eleven
and noon, everybody in at half past seven, the dawn board done by
quarter past nine. Departures are now paced by the work itself --
arrivals and VIP rooms first, then check-outs, then stayovers, each
room free a little before the staggered crew could have cleaned
everything in front of it, with its own jitter, a check-out never
after check-out time -- the rooms shifts stagger the way the guests
leave, a door that opens inside the walk to the next room is walked
to then, a housekeeper back from her break goes straight to the
queue, and a daytime tick sends a free housekeeper to free work
instead of leaving her to an idle poll. The queue still decides who
cleans what and the cleans keep the hotel's standards; a light day
honestly ends early, the late check-out and the DND doors lifted at
two are the afternoon, and the night stays a night. A day already
running on the old minutes is brought onto the paced ones once --
only the simulation's own still-pending gated rooms, only earlier;
a time set by hand, a DND door and anything started stay as they
are. Covered by `tests/test_logo_home.py`, `tests/test_back_buttons.py`
and `tests/test_demo_sim.py`.

## Owner decision 10.12 evening — statistics that look like a product

**Built (Miko, 10.12 evening).** "I looked at your charts in the
statistics. It is a complete disgrace. Making it that ugly took an
effort. Everything must be compact, tooltips, neat and stylish bars
and charts. Compact blocks, not that disgrace you have there." And,
the same evening, the architecture: "I will be extremely upset if the
code is monolithic like in the previous version of the product. Claude
gave instructions how to write and I hope you keep to that logic, those
rules and that method."

So the drawing left the HTTP layer and the pages left the monolith.
`bellmanboard/charts.py` is rendering only -- bars, lines, a donut,
shift bars, KPI strips, no database and no routes; a page hands in the
figures `stats.py` / `insights.py` already counted. The statistics
pages and the period picker moved out of `pages.py` into
`bellmanboard/statspages.py` with their routes, capabilities, forms
and links unchanged; `insightpages.py` and the daily summary use the
same components, never a copy. The styles live where the panel's
styles already lived. Claude's rule stands untouched: **panel pages
run no script** (CSP `script-src 'none'` on every statistics page, a
test says so), so the whole interaction is CSS. A line chart carries
one invisible column per day: hovering, tapping or tabbing to it
lights the vertical guide, the point of every series that day and one
dark tooltip with the date in words and every exact figure with its
unit; the tooltip is clamped inside its chart with container units, so
it never leaves the card or a phone screen. Legend names are real
checkboxes -- unchecking one hides its line, its points and its
tooltip rows with the mouse, a tap or the keyboard. Axes are HTML and
only the lines are SVG, so tick labels stay real text instead of
shrinking with a viewBox on a phone; scales are round ticks, counts
stay whole, a measure far from zero is zoomed with the axis saying so,
a missing day breaks the line, one day is one honest point, and no
smoothing invents a peak.

Every statistics page is one compact dashboard: a KPI strip of even
rows with hairline dividers, small chart cards two or three to a row,
thin rounded bars in each employee's own colour (a percent bar is
measured against 100, not against the best person), a donut with the
total in the middle and shares beside it, shift bars whose every piece
says what it was, compact tables with the figures on the right. The
housekeepers and the technicians got their people charts; a small
chart shows the problem itself on its own scale (rooms late, not a
flat line under the departures) with what it is out of in the note.
The team chart reads in two seconds by default -- the dark overall
score and the three parts that really move (rooms cleaned, quality,
service given), each tooltip figure carrying what it is out of; the
flat parts and the binary Repairs (a percent of one to five tickets)
wait one click away on their honest 0-100 scale, Repairs thin, dashed
and saying its ticket count, and each part keeps its own small chart
and bar on the team page.  A previous period with no work in it is
not a base: the KPI strip says "nothing to compare with", never
"▲ 1177" after an empty month.  No figure, period, form, sorting or
right changed: the Housekeeping
Supervisor and the Front Office Manager still have no statistics, the
Rooms Division Manager still never opens a person, a housekeeper
never reaches the panel's numbers, and a forged name or account
colour cannot break out of a tooltip. French for every new word,
dates and figures included. The section walks the site's own tabs, not buttons glued to the page
head (owner, the same evening: "this sticks out of the style; it must
be integrated in the style of the site"): Overview, Team efficiency,
Housekeepers, Rooms, Operations, Maintenance, Reports and History are
one row of the existing section tabs under Reports in the sidebar,
each tab only for the roles that may open it, the chosen dates riding
every statistics tab, a person lighting Housekeepers and a technician
Maintenance, the ordinary back button untouched.  Covered by
`tests/test_charts.py`, the
no-sideways walk, and screenshots of every page at 1440, 1024, 390
and 320 with the tooltips open.

## Owner check 10.12 late — the team chart, without spaghetti

**Built (Miko, 10.12 late).** The owner looked at the redesigned
"Team efficiency by day" and said it plainly: "not the clearest and
hard to read". He was right: the dark score with three parts over it
was still lines laid over lines, and the other five parts waited
behind "All eight parts on one chart" -- a pot of spaghetti with a
lid on it. That drawer is gone, and on the overview no part is laid
over another at all.

The chart is now the one overall score by day: a confident dark line
with a soft fill, the period average dashed and named on the chart
and in a big figure in the card's head, a tooltip per day with the
exact percent. The scale is calm and says so in percent: 100 always
on top, at least forty points on the card, so a month living at
84-99 % is plainly visible without a zoom dressing its noise up as a
catastrophe, and a bad month still gets the room below it that it
earned. Under it, "What makes the score": the eight parts as tiles,
weakest first -- the percent and a thin bar in the state colour
(green good, amber attention, red action), a small line of the
dynamics on the same 0-100 scale for every tile, and what the
percent is of in words ("29 of 74 tickets closed the same day",
"1,177 of 1,209 rooms cleaned"). Repairs jumps in its own tile,
breaks nobody else's scale and does not shout: the sparkline is calm
slate, its tooltip says "0 of 1 tickets" for the day it jumps on.
Two seconds for the trend, five for the weak part and its percent;
there is no legend to untangle, and no button under the card -- the
section tabs already walk to the team page.

The team page keeps the same one-line chart and gives each part its
own small chart instead of a tile: eight small multiples in the
score's own order, all on the same 0-100 % scale to the figure, the
period's percent and its context in the head, the day's percent and
its n in the tooltip. The only two-line charts left are the two
counts that really are a comparison -- cleaning minutes against the
standard, repair tickets opened against closed the same day -- the
context line grey and dashed in both. A period without repairs keeps
its Repairs tile and card saying "no tickets opened", one day is one
honest point on an axis that still ends at 100, an empty period
invents no tiles. And a previous period with no work in it is no
longer six KPI tiles repeating "nothing to compare with": no base,
no delta line, one quiet sentence under the strip; real deltas are
untouched.

`charts.py` grew the pieces and nothing else -- a sparkline, score
tiles, a ceiling and a named reference line for the line chart,
compact small multiples -- `statspages.py` still only asks
`stats.py` for the figures and lays them out, no figure, right or
calculation changed, panel pages still run no script, French for
every new word. Covered by `tests/test_charts.py` (one series and
eight tiles weakest first, no all-parts drawer, the ticket n for the
period and the day, one scale for the multiples, empty / one day /
no repairs, the quiet no-base note, rights, CSP, French), the
no-sideways walk, and screenshots at 1440, 1024, 390 and 320 with
the main and Repairs tooltips open.

## Owner ask 11.12 — the By day table folds away

**Built (Miko, 11.12).** The owner, on the team page: "I want this
part to be collapsible and expandable." The thirty-row By day table
now starts folded: the card is one slim header -- the title, its own
note and a quiet line saying what is inside ("31 days · 8 Nov —
8 Dec") -- and a click, a tap or the keyboard opens the whole table,
unchanged, and folds it back. No script: the header is a native
`<summary>` in a small shared component (`charts.fold_card`), the
chevron turns while the card is open, a closed card leaves no empty
tail, and the panel CSP still says `script-src 'none'`. No figure,
column, sorting or right changed. Covered by `tests/test_charts.py`
(the component closed by default and escaping a forged title, the
team page fold in English and French), the no-sideways walk, and
Playwright screenshots of the folded and open card at 1440, 390
and 320.


## Owner task 13.12 — own mail for bellmanboard.com (Issue #4)

- Mail runs on our own server: Postfix (SMTP in and out), Dovecot (IMAP and
  delivery), OpenDKIM (signing) — standard Ubuntu packages. No outside
  provider, no Porkbun forwarding. The panel stays stdlib Python.
- Page `/operator/mail`, capability `platform.mail`, given only to the
  platform owner and the Operator (system administrator). Every hotel role
  gets 403/404 on the page and every action; the service layer
  (`mailserver.require`) checks again.
- `mail_boxes` is a platform table: no `hotel_id`, no password column. The
  password hash lives only in `/etc/bellmanboard-mail/users` (Dovecot
  PBKDF2, 100000 rounds), never in the database, git, logs, exports or the
  page. Passwords: at least 12 characters, typed twice.
- The first mailbox is the service box; postmaster@, abuse@, dmarc@ go to it.
- The page never claims mail works when a piece is missing: it checks
  services, ports, outbound port 25, PTR, TLS on the mail host and every DNS
  record live, and names the exact owner step for each missing piece.
- The product outbox sends through this server (127.0.0.1:25).
- The panel runs as `bellman`, never root (see the live fixes below for
  how it tells Postfix to reload).

## Owner ask 13.12 — "Needs attention now" folds away

- Folded by default to one line with the counts (urgent / to look at);
  open on a click. Six rows at most inside, the rest on Alerts.
- Weekly overtime is one line for all people (yellow), not one line each.
- Dark theme: no white separators between rows.


## Owner remarks 13.12 evening — Today, Rooms, Repairs, Handover

- Today: tiles by floor instead of a row per room; type as a list, marks
  as small toggles; counts and a filter on top; one sticky Save.
- Rooms: "Work on the board" folds away; the person can be changed only
  for rooms not started; one Save for all assignments.
- Repairs: one card per ticket; the next step is a button, the rest is
  under Manage.
- Handover: the system fills in the status (rooms not finished by state
  with who, open repairs, guest requests with late ones, missed spot
  checks, people still on shift). People add notes with a topic, a room,
  Important and Needs follow-up. A follow-up carries over day after day
  until someone marks it done (who, when, what was done). "Hand over my
  shift" and "I have read it and take the shift" record who and when
  (table handover_signoffs, schema 22). The night audit note is filed
  under its own topic and is important when it found a problem.


## Miko's live acceptance 13.12 — two mail defects fixed (Issue #4)

- **Creating a mailbox gave 500.** The panel service runs with
  `ProtectSystem=strict` (read-only system, only its data folder
  writable) and `NoNewPrivileges` (so its sudo line could never work).
  Fix, narrow: `setup-mail.sh` installs a systemd drop-in
  `bellmanboard.service.d/mail.conf` with `ReadWritePaths=` for the mail
  folder only; file modes still apply (tls/ stays root-only). Postfix is
  reloaded by a root path unit `bellmanboard-mail-reload.path` that
  watches `<mail folder>/reload`, which the panel touches after a change.
  The sudoers line is removed. If the folder is still not writable the
  page names the step instead of failing.
- **Ports 465 and 993 shown closed while open.** They are TLS from the
  first byte; a plain connection waits for a greeting that never comes.
  They are now checked with a TLS handshake and their greeting (465
  `220`, 993 `* OK`); 25 and 587 as before. The check runs on the server
  itself, so a firewall is never the cause: the firewall advice is gone,
  the step now says the service is not listening and how to see it.


## Owner remarks 13.12 late — Stock, Reports, Today + Rooms

- Today and Rooms are one menu section: the live board (Rooms) first,
  "Plan the day" next to it; the status counters are the board's filter.
- Stock: every Stock page opens with the same overview strip (items,
  below par, floor requests, orders, stock count, suppliers -- each a
  link). Items grouped by category with a level bar against par and a
  "Below par" filter; the purchase list grouped by supplier (one card =
  one order); orders and floor requests as cards, the finished ones
  folded; the stock count grouped by category with a progress bar;
  suppliers as cards. Adding and editing items is folded away.
- Reports: the daily summary and a period report side by side at the
  top, then the archive as one list grouped by day with the filters in
  its header, then the templates as compact cards (settings folded);
  adding a template and rebuilding a day are folded at the bottom.

- Owner, 13.12 late: a manager changes a room by hand from its card
  (/rooms/<id>, a click on any tile): status Ready / To clean (new
  /rooms/status, cap rooms.status, logged and sent to the PMS), DND,
  guests in, urgent, clean first (priority), hold, clean after a time,
  housekeeper, type.
- Owner, 13.12 late: the manager's tools are in sight. On Rooms a bar of
  four named doors -- Plan the day, Housekeepers' plans (order, hand a
  room over, send help), Assign a trainer, Alerts. The room card can send
  a housekeeper to help on that room. The plans page shows today's
  trainers with a link to assign one. "Plans" is now called
  "Housekeepers' plans" and sits right after Rooms.
- Owner, 13.12 late: what a manager does many times a day happens on
  the board itself. A click on a room opens its controls beside the
  board (status, DND, guests in, urgent, priority, hold, clean after,
  give to a housekeeper next or right now, back to the system, send
  help, type); every action returns to the same board with the same
  room open. "Give, with priority" pins the room to the person, puts it
  first and, with "right now", pauses her current room (it resumes
  after); she gets a notification.

## Owner ask 13.12 late — the report generator works on the hotel's own file

- A GM uploads the hotel's own report (End of Day, House Status...). An
  .xlsx is learned cell by cell: each label that names a figure gets the
  cell beside it (right, else below) -- several label/value pairs in one
  row included; merged areas and the hotel's formulas are left alone.
- The words of End of Day reports are understood: total rooms, occupied
  / in house, occupancy %, vacant clean, vacant dirty, out of order,
  DND / refused service, arrivals, departures, stayovers, inspected,
  re-cleans, minutes per room, room attendants, work orders, guest
  requests, lost & found... New figures: rooms in the hotel, occupied at
  the end, occupancy at the end, vacant clean, not cleaned, arrivals,
  departures, stayovers (tasks of the period), people who worked.
- Money and reservations (revenue, ADR, RevPAR, cash, no-shows...) are
  not kept in BellmanBoard: such lines are marked and left as the hotel
  fills them -- never an invented number.
- The report comes out as the hotel's own workbook (logo, colours,
  borders, merged cells, formulas kept; Excel recalculates on opening)
  with the numbers written in. The sample is stored with its template
  (report_templates.sample, schema 23). A .csv / text sample still works
  as before (rows).
