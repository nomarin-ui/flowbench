# Flowbench demo script (10 minutes)

For presenting Flowbench from your laptop. The numbers below come from the demo data. They are
the same on every laptop (fixed seed), so you can say them out loud. The "latest complete
month" depends on today's date (November 2026 during December 2026).

## Before the demo (5 minutes, the day before or an hour before)

1. Stop `npm run dev` if it's running (Ctrl+C, or `npm run stop`).
2. `npm run demo:reset`: a fresh demo folder, so the dashboard and workflows look like this
   script. Your previous demo folder goes to `data/demo-backups/`.
3. `npm run demo` and wait for **"Flowbench demo is running: http://localhost:8000"**.
4. Open <http://localhost:8000> in Edge, maximise the window and zoom to 100% (Ctrl+0).
   Do one dry run of the dashboard: the first run of each query warms up.
5. Rehearsing changes the demo folder. Afterwards stop the demo (Ctrl+C), run
   `npm run demo:reset` again, then `npm run demo`.
6. Colleague watching on their own laptop? Use `npm run demo -- --lan` instead, give them the
   printed `http://192.168…:8000` address, and stop the demo right after: **there is no login.**

Keep the terminal open but out of sight; any server error shows there.

## 1. Open the demo (1 minute)

**Click:** the blue **Open the demo** button in the *Getting started* bar at the top, then
**Got it** to close the bar.

**Say:** "This is Flowbench, our own visual data workflow tool. You build a workflow from steps
on a canvas, see the data under every step, and end up with a dashboard. This one starts from
three tables of a made-up retail company (order lines, orders, customers), joins them, works
out revenue, keeps this year's completed orders, and totals revenue per region."

"Behind the scenes a workflow is a small text file, so it can live in Git. The whole workflow
becomes one SQL query that runs where the data is: DuckDB on this laptop now, Databricks later."

## 2. Canvas and previews (2 minutes)

**Click:** the **joined** step (the second Join).

**Say:** "Clicking a step shows its data below: 348.103 rows, the first 1.000 shown. Each
column shows its type, how many different values it has, and its range."

**Click:** the **this_year** step (the Filter). The settings open on the right.

**Say:** "Every step has its settings on the right. This filter is a plain SQL condition:
109.088 rows pass it. The T and F outputs give the rows that pass and the rows that don't."

**Do:** in **Condition**, change `status` to `stats` (a typo).

**Say:** "If I make a mistake, it tells me in plain words, with a suggestion: *unknown column
'stats' (did you mean 'status'?)*. The steps after it are blocked, not broken."

**Do:** change it back to `status`. The data comes back about a second later.

**Click:** the last step, **ranked**, then **▶ SQL** at the right of the data area.

**Say:** "And this is the single SQL query the whole chain turns into. There's a Copy button,
so an analyst can take it anywhere." Click **▼ SQL** to close it.

## 3. Build a small workflow (3 minutes)

The question: *how many completed orders did each region have?*

1. **Click New** at the top. It asks *"Discard unsaved changes?"* because of the typo
   edit: click **OK**. Type the name `orders-by-region` in the name box at the top left.
2. **Drag Input** from the left onto the canvas. On the right, set **Table** to
   `demo.sales.orders` and **Step name** to `orders` (press Enter). The data shows at once.
3. **Click Input** in the palette again: Table `demo.sales.stores`, name `stores`.
4. **Click Join**, **Filter** and **Summarize** in the palette. Each one is added to the
   canvas. Drag them into a row if they overlap.
5. **Connect**, dragging from a step's right dot to the next step's left dot:
   - `orders` → Join's **L** (top) dot, `stores` → Join's **R** (bottom) dot;
   - Join's **=** output (matched rows) → Filter;
   - Filter's **T** output → Summarize.
6. **Click the Join** and click **+ Add key**. It picks `store_id` by itself, because both
   tables have it.
7. **Click the Filter**, Condition: `status = 'completed'`.
8. **Click Summarize**:
   - **+ Add group column**, choose `region`;
   - **+ Add calculation**, set the output name to `orders`, the function to **count
     distinct** and the column to `order_id`.
9. The result shows 5 rows: North 29.378 down to **East 16.110**. Click **Save**.

**Say while doing it:** "No code except one condition. Every step shows its data straight
away, so you see what you're doing. East is clearly behind; let's see if the dashboard
agrees."

## 4. Dashboard (2 minutes)

**Click:** **Open…** → `revenue-dashboard`, then **Dashboard** at the top.

**Say:**
- "The last step of this workflow is a dashboard step. Total revenue is **€ 67,9M**. The
  latest complete month, November, was € 2,9M, **+40%** on October."
- "The line shows the seasonal pattern: December is the peak every year."
- "By region, **East is the lowest at € 9,3M**, the same story as the workflow we just built."

**Click:** the **East** bar. A chip *region = East* appears and every tile and chart updates.
The region chart keeps all bars, with East marked ✓.

**Say:** "Click a bar and everything filters on it. The numbers are calculated in the
database, not in the browser, so this also works on big tables."

**Click:** ✕ on the chip to clear the filter. Scroll to **Highlights**.

**Say:** "These highlights are rule-based, not AI. *Dec 2025 stands out: revenue € 3.864.239,
+115% vs the usual € 1.799.792 per month.* Click **Why?** under one and it shows the exact rule
and the numbers it compared."

## 5. Data quality, with a fix (2 minutes)

**Scroll** to **Data quality**, below the highlights. **Click** the **customers** button
(score 84,7).

**Say:** "Every input of the dashboard gets a quality score. It's the weakest of four areas:
complete, unique, valid, consistent. Customers scores **84,7, Needs attention**."

**Click:** **How is this calculated?** under **Uniqueness**.

**Say:** "Nothing is hidden: the worst problem costs points by severity, plus the share of the
data affected. Here it's *repeated values in email*: **50 customers share an email** with an
earlier row."

**Click:** the dark-blue **email / Uniqueness** cell in the heat map (1%). The affected rows
appear below the heat map and the issues. Close them with **Close**.

**Click:** **Add fix step** on **Repeated values (email)**.

**Say:** "It adds a step to the workflow that keeps one row per email. The buttons wait a
couple of seconds for the new scores: **84,7 → 94,7**."

**Click:** **Add fix step** on **Empty values (region)** (104 customers have no region).

**Say:** "And a step that writes 'Unknown' into the empty regions: **100**. The score panel
shows *Before the fix steps 84,7 → now 100*, and lists both fix steps."

**Click:** **Review on canvas** in the blue notice.

**Say:** "These are ordinary steps on the canvas, so anyone can see and change them. Nothing
is fixed behind your back. If a problem isn't really a problem, **Accept as expected…**
records who accepted it and why, in the workflow file. **Copy for the data owner** copies an
explanation with example rows, so it can be fixed at the source."

**Close:** "So: tables in, visual steps with live previews, a dashboard out, and a quality
check that explains itself and suggests fixes."

Don't save the dashboard workflow if you want to repeat the quality part, or run
`npm run demo:reset` afterwards.

## If something goes wrong

| What you see | What to do |
| --- | --- |
| `Port 8000 is in use` when starting | `npm run dev` is still running somewhere: `npm run stop`, then `npm run demo`. If something else uses the port: `npm run demo -- --port 8010` and open <http://localhost:8010>. |
| `Failed: Building the frontend` | Run `npm run setup` once (packages missing), then `npm run demo` again. |
| The page is blank or looks old | Reload with Ctrl+F5. Check that the terminal still shows the demo running. |
| "Couldn't load: …" in a tile, or a red message in the data area | Read it out; it says what's wrong. Click **Run** (workflow) or reload the page (dashboard). The terminal shows the details. |
| You made a mess of a workflow | **Open…** the workflow again and click **OK** at *Discard unsaved changes?*. Nothing is saved until you click Save. |
| A fix step went wrong | **Undo** in the blue notice, or **Remove** next to the fix step in the score panel. |
| The demo folder is in a strange state | Ctrl+C in the terminal, `npm run demo:reset`, `npm run demo` (about 30 seconds). |
| The colleague can't open the `--lan` address | Check you are on the same network (guest Wi-Fi often blocks this) and that Windows allowed Python for private networks. Otherwise present from your screen. |
| The *Getting started* bar is gone and you need **Open the demo** | Click **?** at the top right, or use **Open…** → `revenue-by-region`. |
| Everything is slow | The first dashboard load takes a few seconds. Close other heavy programs. Previews show at most 1.000 rows, but they still query all the data. |

Nothing needs the internet: the demo runs entirely on your laptop.
