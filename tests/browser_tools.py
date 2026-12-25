"""Real-browser checks for every tool.

Run: pip install playwright pypdf && playwright install chromium
     python tests/browser_tools.py [chromium|chromium-fallback|firefox|webkit]   (default: chromium)

CI runs chromium and chromium-fallback. chromium-fallback is Chromium with the file
picker API removed, so it takes the download/upload path Firefox and Safari use.
Firefox and WebKit still work locally (playwright install firefox webkit).

Checks, per tool: opening the sample, saving, all CSV exports, phone width, dark
mode and print layout. Chromium also covers the save-conflict warning (it has the
file picker API; its handles are faked in memory) and renders a real PDF.
chromium-fallback, Firefox and WebKit (Safari's engine) use the download/upload fallback instead.
The call sheet, release tracker, credits builder, name supers list, subject tracker, research and archival log, comps tracker, treatment builder, pitch deck builder and archive log also get end-to-end checks
of their own, and the spreadsheet templates are checked against the tools' exports.
The shared code in every tool (shared/tool.js) is checked on the name supers list: merging two copies,
merging in the save warning, who changed what, who has the file open, conflicted copies, and
remembering the open file across tools (served over HTTP so the browser gives real file handles).
The home page dashboard is checked with the sample: its flags against five tools, the calendar file and summaries.
Every tool whose template lists records imports its template without matching, and imports its own export.
Money in other currencies, several and capped fringes, and several rates in a deal memo are checked across the budget tools,
and the waterfall's pari passu tiers, corridors and interest against a worked example. Transcripts, markers and edit lists
import into the interview log, name supers, music cue sheet and clearance log.
"""
import base64, datetime, csv, io, json, math, os, pathlib, re, sys, tempfile
from playwright.sync_api import sync_playwright

root = pathlib.Path(__file__).resolve().parents[1]
sample = (root / 'samples/the-river-keeps.oft.json').read_text()
TOOLS = ['campaign-links', 'clearance-log', 'music-cue-sheet', 'call-sheet', 'release-tracker', 'credits-builder', 'name-supers', 'people', 'subject-tracker', 'research-log', 'comps-tracker', 'treatment-builder', 'pitch-deck', 'grant-calendar', 'narrative-library', 'budget', 'budget-converter', 'finance-plan', 'funder-crm', 'cash-flow', 'shooting-calendar', 'interview-prep', 'field-journal', 'location-scout', 'deal-memos', 'gear-list', 'coi-permit-tracker', 'travel-sheet', 'risk-plan', 'security-checklist', 'camera-sound-reports', 'interview-log', 'daily-production-report', 'expense-log', 'festival-submissions', 'press-list', 'partner-crm', 'discussion-guide', 'archive-log', 'footage-log', 'paper-edit', 'structure-board', 'cut-tracker', 'budget-to-actuals', 'fair-use-log', 'license-tracker', 'clearance-report', 'chain-of-title', 'festival-strategy', 'press-notes', 'stills-library', 'awards-social', 'rights-matrix', 'deliverables', 'qc-tracker', 'waterfall', 'revenue-tracker', 'bookings', 'theory-of-change', 'screening-kit', 'impact-report', 'final-cost-report', 'grant-reports', 'contract-archive', 'script-breakdown', 'stripboard', 'day-out-of-days', 'sides', 'shot-list']
COLLECTIONS = ['project', 'people', 'locations', 'thirdPartyElements', 'contracts', 'assets', 'musicCueSheet', 'callSheets']
PRINT_BTN = {'campaign-links': '#printBtn', 'shot-list': '#printBtn', 'sides': '#printBtn', 'stripboard': '#printBtn', 'day-out-of-days': '#printBtn', 'script-breakdown': '#printBtn', 'contract-archive': '#printBtn', 'grant-reports': '#printBtn', 'final-cost-report': '#printBtn', 'impact-report': '#printBtn', 'screening-kit': '#printBtn', 'theory-of-change': '#printBtn', 'bookings': '#printBtn', 'revenue-tracker': '#printBtn', 'waterfall': '#printBtn', 'qc-tracker': '#printBtn', 'deliverables': '#printBtn', 'rights-matrix': '#printBtn', 'awards-social': '#printBtn', 'stills-library': '#printBtn', 'press-notes': '#printBtn', 'festival-strategy': '#printBtn', 'clearance-log': '#printBtn', 'music-cue-sheet': '#printBtn', 'call-sheet': '#printAllBtn', 'release-tracker': '#printBtn',
             'credits-builder': '#printBtn', 'name-supers': '#printBtn', 'people': '#printBtn', 'subject-tracker': '#printBtn', 'research-log': '#printBtn', 'comps-tracker': '#printBtn', 'treatment-builder': '#printBtn', 'pitch-deck': '#printBtn', 'grant-calendar': '#printBtn', 'narrative-library': '#printBtn', 'budget': '#printBtn', 'budget-converter': '#printBtn', 'finance-plan': '#printBtn', 'funder-crm': '#printBtn', 'cash-flow': '#printBtn', 'shooting-calendar': '#printBtn', 'interview-prep': '#printBtn', 'field-journal': '#printBtn', 'location-scout': '#printBtn', 'deal-memos': '#printBtn', 'gear-list': '#printBtn', 'coi-permit-tracker': '#printBtn', 'travel-sheet': '#printBtn', 'risk-plan': '#printBtn', 'security-checklist': '#printBtn', 'camera-sound-reports': '#printBtn', 'interview-log': '#printBtn', 'daily-production-report': '#printBtn', 'expense-log': '#printBtn', 'festival-submissions': '#printBtn', 'press-list': '#printBtn', 'partner-crm': '#printBtn', 'discussion-guide': '#printBtn', 'archive-log': '#printBtn', 'footage-log': '#printBtn', 'paper-edit': '#printBtn', 'structure-board': '#printBtn', 'cut-tracker': '#printBtn', 'budget-to-actuals': '#printBtn', 'fair-use-log': '#printBtn', 'license-tracker': '#printBtn', 'clearance-report': '#printBtn', 'chain-of-title': '#printBtn'}
PHONE = {'width': 390, 'height': 844}
# The button that opens each tool's main dialog, for the phone-width check. Most tools use #addBtn.
DIALOG_BTN = {'sides': '#editProjectBtn', 'day-out-of-days': '#settingsBtn', 'impact-report': '#addBtn', 'screening-kit': '#addBtn', 'theory-of-change': '#addBtn', 'stills-library': '[data-edit]', 'treatment-builder': '[data-compare]', 'cash-flow': '#settingsBtn', 'discussion-guide': '#projectCsvBtn'}

STUB_PRINT = 'window.print = () => { window.__printed = true; };'
NO_PICKERS = 'delete window.showOpenFilePicker; delete window.showSaveFilePicker; delete window.showDirectoryPicker;'
FALLBACK = False
FAKE_PICKERS = """
window.__file = {name:'proj.oft.json', text: %s};
window.__writes = 0;
const mk = () => ({name: window.__file.name,
  getFile: async () => ({text: async () => window.__file.text, name: window.__file.name}),
  createWritable: async () => { let buf=''; return {write: async d => {buf += d;}, close: async () => {window.__file.text = buf; window.__writes++;}}; },
  queryPermission: async()=>'granted', requestPermission: async()=>'granted'});
window.showOpenFilePicker = async () => [mk()];
window.showSaveFilePicker = async () => mk();
""" % json.dumps(sample)

fails = []
def check(ok, msg):
    print(('PASS ' if ok else 'FAIL ') + msg)
    if not ok:
        fails.append(msg)

def luminance(rgb):
    def ch(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    return 0.2126 * ch(rgb[0]) + 0.7152 * ch(rgb[1]) + 0.0722 * ch(rgb[2])

def contrast(a, b):
    hi, lo = sorted([luminance(a), luminance(b)], reverse=True)
    return (hi + 0.05) / (lo + 0.05)

# Resolves real text and background colors, walking up through transparent layers.
COLORS_JS = """() => {
  const c = document.createElement('canvas').getContext('2d');
  const rgb = v => { c.clearRect(0,0,1,1); c.fillStyle = '#000'; c.fillStyle = v; c.fillRect(0,0,1,1); const d = c.getImageData(0,0,1,1).data; return [d[0],d[1],d[2],d[3]/255]; };
  const bg = el => { for (let e = el; e; e = e.parentElement) { const v = rgb(getComputedStyle(e).backgroundColor); if (v[3] > 0.99) return v.slice(0,3); } return [255,255,255]; };
  const pairs = {};
  for (const [k, sel] of Object.entries({page: 'body', heading: 'h1', button: '.btn:not(.primary):not(.danger)', primary: '.btn.primary', footer: 'footer p'})) {
    const el = document.querySelector(sel);
    if (el && (sel === 'body' || el.offsetParent !== null)) pairs[k] = [rgb(getComputedStyle(el).color).slice(0,3), bg(el)];
  }
  return pairs;
}"""

def new_page(browser, name, fake, extra='', **ctx):
    context = browser.new_context(accept_downloads=True, **ctx)
    page = context.new_page()
    errs = []
    page.on('pageerror', lambda e: errs.append(str(e)))
    page.add_init_script(STUB_PRINT + (NO_PICKERS if FALLBACK else '') + (FAKE_PICKERS if fake else '') + extra)
    page.goto('file://%s/tools/%s/index.html' % (root, name))
    page.wait_for_load_state('networkidle')
    return context, page, errs

def open_sample(page, fake):
    if fake:
        page.click('#openBtn')
    else:
        page.set_input_files('#fileInput', files=[{'name': 'proj.oft.json', 'mimeType': 'application/json', 'buffer': sample.encode()}])
    page.wait_for_function("document.getElementById('filmMeta').textContent.trim() !== ''")

def horizontal_overflow(page):
    return page.evaluate('document.documentElement.scrollWidth - document.documentElement.clientWidth')

def test_core(browser, name, fake):
    ctx, pg, errs = new_page(browser, name, fake)
    open_sample(pg, fake)
    check('River' in pg.inner_text('#filmTitle'), 'sample opens')
    for col in COLLECTIONS:
        pg.click('#projectCsvBtn')
        pg.select_option('#projectCsvCollection', col)
        with pg.expect_download() as d:
            pg.click('#projectCsvForm button[type=submit]')
        text = open(d.value.path(), encoding='utf-8-sig').read()
        check(d.value.suggested_filename.endswith('-%s.csv' % col) and len(list(csv.reader(io.StringIO(text)))) >= 1, 'csv export %s' % col)
    if fake:
        pg.click('#saveBtn'); pg.wait_for_timeout(300)
        check(pg.evaluate('window.__writes') == 1 and not pg.is_visible('#conflictDialog'), 'clean save writes, no conflict')
        ext = json.loads(pg.evaluate('window.__file.text')); ext['project']['title'] = 'CHANGED EXTERNALLY'
        pg.evaluate('t => window.__file.text = t', json.dumps(ext))
        pg.click('#saveBtn'); pg.wait_for_timeout(300)
        check(pg.is_visible('#conflictDialog') and 'CHANGED EXTERNALLY' in pg.evaluate('window.__file.text'), 'conflict warns and leaves the file alone')
        pg.click('#conflictCancelBtn')
        check(not pg.is_visible('#conflictDialog'), 'keep editing closes the dialog')
        pg.click('#saveBtn'); pg.wait_for_timeout(300)
        writes = pg.evaluate('window.__writes')
        pg.click('#conflictOverwriteBtn'); pg.wait_for_timeout(300)
        check(pg.evaluate('window.__writes') == writes + 1 and 'CHANGED EXTERNALLY' not in pg.evaluate('window.__file.text'), 'overwrite replaces the file')
        pg.evaluate('t => window.__file.text = t', json.dumps(ext))
        pg.click('#saveBtn'); pg.wait_for_timeout(300)
        pg.click('#conflictReloadBtn'); pg.wait_for_timeout(300)
        check('CHANGED EXTERNALLY' in pg.content(), 'reload latest shows the newer file')
        pg.evaluate('t => window.__file.text = t', json.dumps(dict(ext, project=dict(ext['project'], title='AGAIN'))))
        pg.click('#saveBtn'); pg.wait_for_timeout(300)
        with pg.expect_download() as d:
            pg.click('#conflictCopyBtn')
        check(d.value.suggested_filename.endswith('.json'), 'save a copy downloads')
    else:
        with pg.expect_download() as d:
            pg.click('#saveBtn')
        saved = json.loads(open(d.value.path(), encoding='utf-8').read())
        check(saved.get('project', {}).get('title') == 'The River Keeps', 'save downloads the project file')
        pg.set_input_files('#fileInput', files=[{'name': 'again.oft.json', 'mimeType': 'application/json', 'buffer': json.dumps(saved).encode()}])
        pg.wait_for_timeout(300)
        check('River' in pg.inner_text('#filmTitle'), 'saved file reopens')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_skip_link(browser, name):
    ctx = browser.new_context(); pg = ctx.new_page()
    pg.goto('file://%s/tools/%s/index.html' % (root, name))
    pg.keyboard.press('Tab')
    first = pg.evaluate("() => [document.activeElement.className, document.activeElement.getAttribute('href')]")
    pg.keyboard.press('Enter')
    check(first == ['skip-link', '#main'] and pg.evaluate("() => location.hash === '#main' && !!document.querySelector('main#main')"), 'the first Tab reaches a skip link to the main content')
    pg.click('a.home-link'); pg.wait_for_load_state('load')
    check(pg.url.endswith('/index.html') and '/tools/' not in pg.url and pg.locator('#tools').count() == 1, 'the header links back to the toolkit home page')
    ctx.close()

def test_phone(browser, name, fake):
    ctx, pg, errs = new_page(browser, name, fake, viewport=PHONE)
    check(horizontal_overflow(pg) <= 1, 'phone: empty state does not scroll sideways')
    open_sample(pg, fake)
    check(horizontal_overflow(pg) <= 1, 'phone: loaded project does not scroll sideways (%spx over)' % horizontal_overflow(pg))
    for sel in ['#saveBtn', '#openBtn']:
        box = pg.locator(sel).bounding_box()
        check(box is not None and box['x'] >= 0 and box['x'] + box['width'] <= PHONE['width'] + 1, 'phone: %s fits on screen' % sel)
    pg.locator(DIALOG_BTN.get(name, '#addBtn')).first.click(); pg.wait_for_timeout(300)
    # Some editors slide in; measure once the animation is over, however slow the machine.
    pg.wait_for_function("() => document.getAnimations().every(a => a.playState !== 'running')")
    box = pg.locator('dialog[open]').first.bounding_box()
    check(box is not None and box['x'] >= 0 and box['x'] + box['width'] <= PHONE['width'] + 1, 'phone: editor fits on screen')
    check(horizontal_overflow(pg) <= 1, 'phone: editor does not scroll the page sideways')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_dark(browser, name, fake):
    for scheme in ['light', 'dark']:
        ctx, pg, errs = new_page(browser, name, fake, color_scheme=scheme)
        open_sample(pg, fake)
        pairs = pg.evaluate(COLORS_JS)
        page_bg = pairs['page'][1]
        if scheme == 'dark':
            check(luminance(page_bg) < 0.2, 'dark mode: page background is dark %s' % page_bg)
        else:
            check(luminance(page_bg) > 0.6, 'light mode: page background is light %s' % page_bg)
        for k, (fg, bg) in pairs.items():
            ratio = contrast(fg, bg)
            check(ratio >= 4.5, '%s mode: %s text contrast %.1f:1' % (scheme, k, ratio))
        ctx.close()

def test_print(browser, name, fake, can_pdf):
    ctx, pg, errs = new_page(browser, name, fake)
    open_sample(pg, fake)
    pg.click(PRINT_BTN[name]); pg.wait_for_timeout(300)
    check(pg.evaluate('window.__printed === true'), 'print dialog is requested')
    pg.emulate_media(media='print')
    check(pg.is_visible('#report') and not pg.is_visible('.page'), 'print view shows only the report')
    check('The River Keeps' in pg.inner_text('#report'), 'report names the film')
    if can_pdf:
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(pg.pdf(prefer_css_page_size=True)))
        pdf_text = ' '.join(p.extract_text() or '' for p in reader.pages)
        check(len(reader.pages) >= 1 and 'The River Keeps' in pdf_text, 'PDF renders %d page(s) with the film title' % len(reader.pages))
        if name == 'call-sheet':
            days = len(json.loads(sample)['callSheets'])
            check(len(reader.pages) == days, 'PDF has one page per shoot day (%d)' % days)
            check('General call' in pdf_text and '7:00' in pdf_text, 'PDF has the call time')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_call_sheet_export(browser, fake):
    ctx, pg, errs = new_page(browser, 'call-sheet', fake)
    open_sample(pg, fake)
    with pg.expect_download() as d:
        pg.click('#sheetCsvBtn')
    txt = open(d.value.path(), encoding='utf-8-sig').read()
    check(txt.startswith('CALL SHEET') and 'CREW AND CAST' in txt, 'all-days spreadsheet export')
    template = (root / 'templates/call-sheet-template.csv').read_text()
    keep = ('CALL SHEET', 'SCHEDULE', 'CREW AND CAST', 'NOTES', 'Film', 'General call', 'Nearest hospital', 'Time', 'Name', 'Prepared by')
    skeleton = lambda t: [r[0] for r in csv.reader(io.StringIO(t)) if r and r[0] in keep]
    check(skeleton(template) == skeleton(txt), 'export layout matches the blank template')
    pg.locator('[data-id]').first.click(); pg.wait_for_timeout(200)
    with pg.expect_download() as d:
        pg.click('#sheetCsvDayBtn')
    check('-call-sheet-' in d.value.suggested_filename, 'single-day spreadsheet export')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

# A project folder in memory, for the release tracker's "Connect project folder" (Chromium only).
FAKE_DIR = """
window.__dir = {'proj.oft.json': ''};
const fsFile = path => ({name: path.split('/').pop(), isSameEntry: async () => true,
  getFile: async () => new File([window.__dir[path]], path.split('/').pop()),
  createWritable: async () => { const parts = []; return {write: async d => { parts.push(d); }, close: async () => { window.__dir[path] = await new Blob(parts).text(); }}; }});
const fsDir = (prefix, name) => ({name,
  getDirectoryHandle: async n => fsDir(prefix + n + '/', n),
  getFileHandle: async (n, o) => { const path = prefix + n; if (!(path in window.__dir)) { if (o && o.create) window.__dir[path] = ''; else throw new DOMException('Not found', 'NotFoundError'); } return fsFile(path); }});
window.showDirectoryPicker = async () => fsDir('', 'River Keeps');
"""

def test_release_tracker(browser, fake):
    ctx, pg, errs = new_page(browser, 'release-tracker', fake, extra=FAKE_DIR if fake else '')
    pg.clock.set_fixed_time('2026-11-01T09:00:00')  # coverage depends on which releases have run out, so pin today
    open_sample(pg, fake)
    check(pg.inner_text('#covHeadline') == '2 of 7 covered', 'coverage counts the sample (%s)' % pg.inner_text('#covHeadline'))
    missing = pg.locator('.cov-line.is-missing').all_inner_texts()
    check(any('Marcus Bell' in t for t in missing) and any('Riverside levee' in t for t in missing), 'flags a person and a location with no release on file')
    check('Riverside levee' in pg.inner_text('#placesCov'), 'a location on a call sheet counts as filmed')

    # Start a release from a flagged person, sign it and attach a scan.
    pg.click('#peopleCov .is-missing:has-text("Marcus Bell") .cov-sig')
    check(pg.is_visible('#editor') and pg.input_value('#f-type') == 'appearance release', 'flagged person opens a new appearance release')
    check(pg.eval_on_selector_all('#peopleList input:checked', 'els => els.map(e => e.value)') == ['person-marcus-bell'], 'the flagged person is already checked')
    pg.select_option('#f-status', 'signed')
    check(len(pg.input_value('#f-signedDate')) == 10, 'marking it signed fills in today')
    if fake:
        pg.click('#connectFolderBtn'); pg.wait_for_timeout(200)
        check('River Keeps' in pg.inner_text('#folderNote'), 'project folder connects')
    pg.set_input_files('#scanInput', files=[{'name': 'marcus-release.pdf', 'mimeType': 'application/pdf', 'buffer': b'%PDF-1.4 fake'}])
    check('marcus-release.pdf' in pg.inner_text('#scanList'), 'attached scan is listed')
    pg.click('#addFootBtn'); pg.select_option('#footRows [data-f="mediaReportId"]', 'report-a001'); pg.select_option('#footRows [data-f="clipId"]', label='A001C002')
    pg.fill('#footRows [data-f="tcIn"]', '08:31:52'); pg.fill('#footRows [data-f="note"]', 'His walk along the levee')
    pg.click('#editorSubmit'); pg.wait_for_timeout(300)
    check(not pg.is_visible('#editor'), 'saving closes the editor')
    check('is-covered' in pg.get_attribute('#peopleCov .cov-line:has-text("Marcus Bell")', 'class'), 'person is now covered')
    if fake:
        check(pg.evaluate("window.__dir['releases/marcus-release.pdf']") == '%PDF-1.4 fake', 'scan is copied into the releases folder')

    # A crowd notice is logged, but doesn't stand in for anyone's release.
    pg.click('#addBtn'); pg.select_option('#f-type', 'crowd notice')
    check(pg.is_visible('#f-posted') and pg.locator('#f-status option[value="signed"]').inner_text() == 'Posted', 'a crowd notice asks where it was posted')
    pg.fill('#f-posted', 'Both ends of the levee path'); pg.fill('#f-crowd', '40'); pg.select_option('#f-status', 'signed'); pg.check('#locationsList input[value="location-riverside-levee"]')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check('is-covered' not in pg.get_attribute('#placesCov .cov-line:has-text("Riverside levee")', 'class'), "a crowd notice doesn't count as a location release")

    # Blank forms to print and sign.
    pg.click('#blankBtn'); pg.select_option('#b-for', 'person-ruth-hammond')
    check('{company}' in pg.input_value('#b-text') and 'permission to film' in pg.input_value('#b-text'), 'starts from sample wording')
    pg.fill('#b-text', 'Our attorney\'s wording for {company}.'); pg.click('#blankForm button[type=submit]'); pg.wait_for_timeout(200)
    r = pg.inner_text('#report')
    check('Appearance release' in r and 'Ruth Hammond' in r and "Our attorney's wording for Lowwater Films." in r and 'Signature' in r, 'prints a blank appearance release with the name filled in')
    pg.click('#blankBtn'); pg.select_option('#b-kind', 'group'); pg.fill('#b-count', '6'); pg.click('#blankForm button[type=submit]'); pg.wait_for_timeout(200)
    check(pg.locator('#report .bf-t tbody tr').count() == 6 and 'Group release' in pg.inner_text('#report'), 'prints a group sign-in sheet')
    pg.click('#blankBtn'); pg.select_option('#b-kind', 'crowd'); pg.click('#blankForm button[type=submit]'); pg.wait_for_timeout(200)
    check('Notice of filming' in pg.inner_text('#report') and 'may appear in the film' in pg.inner_text('#report'), 'prints a crowd notice to post')
    pg.click('#blankBtn'); pg.select_option('#b-kind', 'appearance')
    check(pg.input_value('#b-text') == "Our attorney's wording for {company}.", 'keeps your own wording for next time')
    pg.click('#b-cancel')

    # Decline a pending release.
    pg.click('#peopleCov .cov-line:has-text("Leon Pryor") .cov-sig')
    pg.select_option('#f-status', 'declined')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check('is-declined' in pg.get_attribute('#peopleCov .cov-line:has-text("Leon Pryor")', 'class'), 'declined release is flagged')

    # Take someone off camera.
    pg.click('#onCameraBtn')
    pg.uncheck('#ocPeople input[value="person-daniel-okafor"]')
    pg.click('#onCameraForm button[type=submit]'); pg.wait_for_timeout(200)
    check('Daniel Okafor' not in pg.inner_text('#peopleCov'), 'unchecked person leaves the on-camera list')

    # A materials release links to clearance log items, and deleting it unlinks them.
    pg.click('#addBtn')
    pg.select_option('#f-type', 'materials release')
    pg.fill('#f-title', 'Temporary materials release')
    pg.check('#elementsList input[value="sample-01"]')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    pg.select_option('#statusFilter', 'pending')
    check(pg.locator('#rows tr[data-id]').count() >= 1, 'status filter shows matching releases')
    pg.select_option('#statusFilter', 'all')
    with pg.expect_download() as d:
        pg.click('#csvBtn')
    rel_csv = open(d.value.path(), encoding='utf-8-sig').read()
    check('Marcus Bell' in rel_csv and 'Temporary materials release' in rel_csv, 'releases CSV lists the new releases')

    def saved_project():
        if fake:
            pg.click('#saveBtn'); pg.wait_for_timeout(300)
            return json.loads(pg.evaluate('window.__file.text'))
        with pg.expect_download() as d:
            pg.click('#saveBtn')
        return json.loads(open(d.value.path(), encoding='utf-8').read())

    data = saved_project()
    temp = next(c for c in data['contracts'] if c['title'] == 'Temporary materials release')
    el = next(e for e in data['thirdPartyElements'] if e['id'] == 'sample-01')
    check(temp['id'] in el.get('contractIds', []), 'materials release is recorded on the clearance log item')
    marcus = next(c for c in data['contracts'] if 'person-marcus-bell' in c.get('personIds', []) and c.get('status') == 'signed')
    notice = next(c for c in data['contracts'] if c.get('type') == 'crowd notice')
    check(marcus['footage'] == [{'mediaReportId': 'report-a001', 'clipId': marcus['footage'][0]['clipId'], 'tcIn': '08:31:52', 'note': 'His walk along the levee'}] and notice['postedAt'] == 'Both ends of the levee path' and notice['crowdSize'] == 40
          and data['releaseForms'] == {'appearance': "Our attorney's wording for {company}."}, 'saves the footage a release covers, the crowd notice and your wording')
    marcus = next(c for c in data['contracts'] if 'person-marcus-bell' in c.get('personIds', []))
    scan = next(a for a in data['assets'] if a['id'] in marcus.get('assetIds', []))
    check(marcus['status'] == 'signed' and scan['type'] == 'release scan' and scan['relativePath'] == 'releases/marcus-release.pdf', 'saved release has its scan as an asset')
    people = {p['id']: p for p in data['people']}
    check(people['person-daniel-okafor'].get('onCamera') is False and people['person-marcus-bell'].get('onCamera') is True, 'on-camera choices are saved')
    original = json.loads(sample)
    music = next(e for e in data['thirdPartyElements'] if e['id'] == 'sample-03')
    check(music.get('music') == next(e for e in original['thirdPartyElements'] if e['id'] == 'sample-03')['music']
          and data.get('callSheets') == original['callSheets'] and data.get('musicCueSheet') == original['musicCueSheet'], 'other tools\' data is unchanged')

    pg.click('#rows tr:has-text("Temporary materials release") .el-name')
    pg.once('dialog', lambda dlg: dlg.accept())
    pg.click('#deleteBtn'); pg.wait_for_timeout(300)
    data = saved_project()
    el = next(e for e in data['thirdPartyElements'] if e['id'] == 'sample-01')
    before = next(e for e in original['thirdPartyElements'] if e['id'] == 'sample-01')
    check(not any(c['title'] == 'Temporary materials release' for c in data['contracts']) and el.get('contractIds') == before.get('contractIds'),
          'deleting a release unlinks its clearance log items and keeps their other contracts')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_credits_builder(browser, fake):
    ctx, pg, errs = new_page(browser, 'credits-builder', fake)
    open_sample(pg, fake)
    check(pg.inner_text('#reqCount') == '2 of 4 in the credits as required', 'flags the required credits that are missing, including deal memos (%s)' % pg.inner_text('#reqCount'))
    crawl = pg.inner_text('#crawl')
    check('Lena Ward' in crawl and 'Muddy Water Hymn' in crawl and 'levee at night' not in crawl.lower(), 'crawl shows people and songs, without excluded score cues')

    pg.click('#reqs [data-addreq="contract-rchs-license"]'); pg.wait_for_timeout(200)
    check(pg.inner_text('#reqCount') == '3 of 4 in the credits as required', 'adding the required wording meets it (%s)' % pg.inner_text('#reqCount'))

    pg.click('#exportBtn')
    text = pg.inner_text('#exportPreview')
    check('Directed by\nLena Ward' in text and 'Written by Earl Whitaker and June Whitaker' in text and 'Published by Delta Song Publishing (BMI)' in text,
          'text export has credits and music lines')
    check('Riverside County Historical Society' in text and 'Riverside Courier' not in text, 'text export lists archival sources, without excluded ones')
    pg.check('input[name=layout][value=columns]')
    check('Directed by\tLena Ward' in pg.inner_text('#exportPreview'), 'two-column layout uses a tab')
    with pg.expect_download() as d:
        pg.click('#downloadTxtBtn')
    check(d.value.suggested_filename.endswith('-end-credits-two-columns.txt') and 'Directed by\tLena Ward' in open(d.value.path(), encoding='utf-8').read(),
          'text file downloads')
    check(not pg.is_visible('#exportDialog'), 'export dialog closes after download')

    pg.click('#addBtn'); pg.fill('#f-role', 'Gaffer'); pg.fill('#f-names', 'Jo Park')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check('Jo Park' in pg.inner_text('#crawl'), 'new credit shows in the crawl')
    rows = pg.locator('#entries .entry')
    last = rows.count() - 1
    pg.click('[data-up="%d"]' % last); pg.wait_for_timeout(100)
    check('Gaffer' in rows.nth(last - 1).inner_text(), 'moving a credit up reorders it')

    pg.click('[data-edit="credit-post-supervisor"]')
    pg.click('#deleteBtn'); pg.wait_for_timeout(200)
    check('Sam Okafor' in pg.inner_text('#uncredited'), 'removing a credit lists the person as not credited')
    pg.click('#uncredited [data-skip="person-sam-okafor"]'); pg.wait_for_timeout(200)
    check('Sam Okafor' not in pg.inner_text('#uncredited'), 'marking someone not credited takes them off the list')

    pg.click('#addReqBtn')
    pg.select_option('#r-contract', '')
    pg.fill('#r-title', 'Test archive license')
    pg.select_option('#r-element', 'sample-07')
    pg.fill('#r-text', 'Courtesy of the Test Archive')
    pg.click('#reqForm button[type=submit]'); pg.wait_for_timeout(200)
    check(pg.inner_text('#reqCount') == '3 of 5 in the credits as required', 'a new requirement is flagged until the credits include it (%s)' % pg.inner_text('#reqCount'))
    pg.click('#reqs li:has-text("Courtesy of the Test Archive") [data-addreq]'); pg.wait_for_timeout(200)
    check(pg.inner_text('#reqCount') == '4 of 5 in the credits as required', 'adding its wording meets it')
    pg.click('#reqs li:has-text("Courtesy of the Test Archive") [data-editreq]')
    pg.select_option('#r-place', 'opening'); pg.select_option('#r-size', '125'); pg.click('#reqForm button[type=submit]'); pg.wait_for_timeout(200)
    li = pg.inner_text('#reqs li:has-text("Courtesy of the Test Archive")')
    check(pg.inner_text('#reqCount') == '3 of 5 in the credits as required' and "It's in the end credits; the contract requires the opening titles." in li and "It's standard size; the contract requires at least 125% of standard." in li, 'checks where a required credit appears and how big it is')
    pg.click('#entries li:has-text("Courtesy of the Test Archive") [data-edit]')
    pg.select_option('#f-place', 'opening'); pg.select_option('#f-size', '150'); pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check(pg.inner_text('#reqCount') == '4 of 5 in the credits as required' and 'opening titles' in pg.inner_text('#crawl').lower() and 'Opening titles · 150%' in pg.inner_text('#entries'), 'moving it to the opening titles at a larger size meets the requirement')

    pg.click('#playBtn')
    check('is-playing' in pg.get_attribute('#screen', 'class'), 'play crawl starts the roll')
    pg.click('#playBtn')
    check('is-playing' not in pg.get_attribute('#screen', 'class'), 'stop crawl ends it')

    if fake:
        pg.click('#saveBtn'); pg.wait_for_timeout(300)
        data = json.loads(pg.evaluate('window.__file.text'))
    else:
        with pg.expect_download() as d:
            pg.click('#saveBtn')
        data = json.loads(open(d.value.path(), encoding='utf-8').read())
    entries = data['credits']['entries']
    check(any(e.get('role') == 'Gaffer' and e.get('names') == ['Jo Park'] for e in entries) and data['credits'].get('notCredited') == ['person-sam-okafor'],
          'credits and not-credited choices are saved')
    lic = next((c for c in data['contracts'] if c.get('title') == 'Test archive license'), {})
    el = next(e for e in data['thirdPartyElements'] if e['id'] == 'sample-07')
    req_entry = next(e for e in entries if e.get('text') == 'Courtesy of the Test Archive')
    check(lic.get('requiredPlacement') == 'opening' and lic.get('requiredSize') == 125 and req_entry.get('placement') == 'opening' and req_entry.get('size') == 150, 'saves where a credit appears, its size and what the contract requires')
    check(lic.get('requiredCredit') == 'Courtesy of the Test Archive' and lic.get('thirdPartyElementIds') == ['sample-07'] and lic.get('id') in el.get('contractIds', []),
          'new license is saved and linked to its clearance log item')
    original = json.loads(sample)
    song = lambda d: next(e for e in d['thirdPartyElements'] if e['id'] == 'sample-03').get('music')
    check(data['people'] == original['people'] and data.get('callSheets') == original['callSheets'] and data.get('musicCueSheet') == original['musicCueSheet']
          and song(data) == song(original), "other tools' data is unchanged")
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

    # Drafting from the project, on the sample with its credits taken out.
    ctx, pg, errs = new_page(browser, 'credits-builder', False)
    bare = json.loads(sample); bare.pop('credits')
    pg.set_input_files('#fileInput', files=[{'name': 'bare.oft.json', 'mimeType': 'application/json', 'buffer': json.dumps(bare).encode()}])
    pg.wait_for_function("document.getElementById('filmMeta').textContent.trim() !== ''")
    check(pg.is_visible('#fillBtn'), 'a project without credits offers a draft')
    pg.click('#fillBtn'); pg.wait_for_timeout(200)
    roles = [t.split('\n')[0] for t in pg.locator('#entries .entry .what').all_inner_texts()]
    check(roles[:6] == ['Director', 'Producer', 'Editor', 'Director of photography', 'Composer', 'Featuring'], 'draft puts key creatives first, then featuring %s' % roles[:6])
    crawl = pg.inner_text('#crawl')
    check('Daniel Okafor' in crawl and 'Muddy Water Hymn' in crawl and 'All rights reserved' in crawl, 'draft has people, music and a copyright line')
    check(pg.inner_text('#reqCount') == '4 of 4 in the credits as required', 'draft includes the required wording, deal memo credits too (%s)' % pg.inner_text('#reqCount'))
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

# Each spreadsheet template's columns must appear in its tool's CSV export, in the same order.
TEMPLATE_EXPORTS = [('campaign-links', 'campaign-links-template.csv'), ('shot-list', 'shot-list-template.csv'), ('script-breakdown', 'script-breakdown-template.csv'), ('contract-archive', 'contract-archive-template.csv'), ('final-cost-report', 'final-cost-report-template.csv'), ('impact-report', 'impact-results-template.csv'), ('theory-of-change', 'theory-of-change-template.csv'), ('bookings', 'bookings-template.csv'), ('revenue-tracker', 'revenue-template.csv'), ('waterfall', 'waterfall-template.csv'), ('qc-tracker', 'qc-issues-template.csv'), ('deliverables', 'deliverables-template.csv'), ('rights-matrix', 'rights-matrix-template.csv'), ('stills-library', 'stills-caption-sheet-template.csv'), ('festival-strategy', 'festival-strategy-template.csv'), ('fair-use-log', 'fair-use-template.csv'), ('license-tracker', 'licenses-template.csv'), ('clearance-report', 'clearance-report-template.csv'), ('chain-of-title', 'chain-of-title-template.csv'), ('structure-board', 'structure-board-template.csv'), ('cut-tracker', 'cut-notes-template.csv'), ('budget-to-actuals', 'cost-report-template.csv'), ('footage-log', 'footage-log-template.csv'), ('paper-edit', 'paper-edit-template.csv'), ('press-list', 'press-list-template.csv'), ('partner-crm', 'partner-crm-template.csv'), ('camera-sound-reports', 'camera-and-sound-reports-template.csv'), ('interview-log', 'interview-moments-template.csv'), ('travel-sheet', 'travel-sheet-template.csv'), ('risk-plan', 'risk-assessment-template.csv'), ('security-checklist', 'security-checklist-template.csv'), ('gear-list', 'gear-list-template.csv'), ('coi-permit-tracker', 'certificates-and-permits-template.csv'), ('location-scout', 'location-scout-template.csv'), ('deal-memos', 'deal-memos-template.csv'), ('shooting-calendar', 'shooting-calendar-template.csv'), ('interview-prep', 'interview-questions-template.csv'), ('funder-crm', 'funder-crm-template.csv'), ('cash-flow', 'cash-flow-template.csv'), ('budget', 'budget-template.csv'), ('finance-plan', 'finance-plan-template.csv'), ('grant-calendar', 'grant-calendar-template.csv'), ('clearance-log', 'clearance-log-template.csv'), ('release-tracker', 'release-log-template.csv'),
                    ('music-cue-sheet', 'music-cue-sheet-template.csv'), ('name-supers', 'name-supers-template.csv'),
                    ('subject-tracker', 'subject-tracker-template.csv'), ('research-log', 'research-log-template.csv'),
                    ('comps-tracker', 'comps-tracker-template.csv'), ('festival-submissions', 'festival-submissions-template.csv')]

def test_name_supers(browser, fake):
    ctx, pg, errs = new_page(browser, 'name-supers', fake)
    open_sample(pg, fake)
    rows = pg.inner_text('#rows')
    check('Close to Marcus Bell in the project' in rows, 'flags a typed name close to someone in the project')
    check('Changed: title was "Levee board member"' in rows and 'New since export' in rows, 'flags changes since the last export')
    check('Marcus Bell' in pg.inner_text('#missing'), 'lists people on camera without a super')
    pg.click('[data-link="super-foreman"]'); pg.wait_for_timeout(200)
    check('Close to Marcus Bell' not in pg.inner_text('#rows') and 'Everyone on camera has a super' in pg.inner_text('#missing'), 'using the project spelling links the super')

    pg.click('[data-edit="super-ruth"]')
    pg.fill('#f-name', 'Ruth A. Hammond'); pg.fill('#f-tc', '1:02'); pg.click('#editorSubmit'); pg.wait_for_timeout(100)
    check(pg.is_visible('#editor'), 'a badly formed timecode is refused')
    pg.fill('#f-tc', '01:00:30:00'); pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check(pg.locator('#rows .nm').first.inner_text() == 'Ruth A. Hammond', 'supers sort by timecode, with the fixed spelling')

    pg.click('#addBtn'); pg.select_option('#f-person', ''); pg.fill('#f-name', 'Archival narrator'); pg.fill('#f-title', 'Voice, 1965 newsreel')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check('Archival narrator' in pg.inner_text('#rows'), 'adds a super for someone not in the project')

    with pg.expect_download() as d:
        pg.click('#csvBtn')
    lines = list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
    check(lines[0] == ['First appears', 'Name', 'Title', 'Notes', 'Since last export', 'Also appears', 'Kind'] and lines[1][:2] == ['01:00:30:00', 'Ruth A. Hammond'] and lines[1][4].startswith('Changed'),
          'export lists supers in order with what changed')
    check('No changes since then' in pg.inner_text('#since') and 'New since export' not in pg.inner_text('#rows'), 'export resets the change flags')

    if fake:
        pg.click('#saveBtn'); pg.wait_for_timeout(300)
        data = json.loads(pg.evaluate('window.__file.text'))
    else:
        with pg.expect_download() as d:
            pg.click('#saveBtn')
        data = json.loads(open(d.value.path(), encoding='utf-8').read())
    people = {p['id']: p for p in data['people']}
    foreman = next(e for e in data['supers']['entries'] if e['id'] == 'super-foreman')
    check(people['person-ruth-hammond']['name'] == 'Ruth A. Hammond' and foreman.get('personId') == 'person-marcus-bell' and 'name' not in foreman,
          'spelling fixes and links are saved to the project')
    check(len(data['supers']['lastExport']['entries']) == 5, 'the export snapshot is saved')
    original = json.loads(sample)
    check(data.get('credits') == original['credits'] and data.get('callSheets') == original['callSheets'] and data['contracts'] == original['contracts'], "other tools' data is unchanged")
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

VCF = ('BEGIN:VCARD\r\nVERSION:3.0\r\nPRODID:-//Apple Inc.//macOS//EN\r\nN:Whitfield;Dana;;;\r\nFN:Dana Whitfield\r\nORG:Riverbend Documentary Fund;\r\nitem1.EMAIL;type=INTERNET;type=pref:dana@example.org\r\nTEL;type=CELL;type=VOICE:+1 555 0100\r\nEND:VCARD\r\n'
       'BEGIN:VCARD\r\nVERSION:3.0\r\nFN:Omar Haddad\r\nN:Haddad;Omar;;;\r\nORG:Prairie Arts Council\r\nTITLE:Grants manager\r\nEMAIL;TYPE=INTERNET;TYPE=WORK:omar@example.net\r\nNOTE:Met at the spring\r\n  forum\\, interested in rivers\r\nEND:VCARD\r\n'
       'BEGIN:VCARD\r\nVERSION:2.1\r\nN;LANGUAGE=en-us:Lindqvist;Sofie\r\nFN:Sofie Lindqvist\r\nORG;CHARSET=UTF-8;ENCODING=QUOTED-PRINTABLE:=C3=85kerby Films\r\nEMAIL;PREF;INTERNET:sofie@example.com\r\nEND:VCARD\r\n'
       'BEGIN:VCARD\r\nVERSION:3.0\r\nFN:Ruth Hammond\r\nEMAIL:ruth@example.org\r\nEND:VCARD\r\n')


def test_vcard(browser, fake):
    # Contacts from an address book, in the four tools that keep contacts.
    for tool, key in [('funder-crm', 'funders'), ('partner-crm', 'partners'), ('press-list', 'pressOutlets'), ('subject-tracker', 'subjects')]:
        original = json.loads(sample)
        ctx, pg, errs = new_page(browser, tool, fake)
        open_sample(pg, fake)
        with pg.expect_file_chooser() as fc:
            pg.click('#oftVcardBtn')
        fc.value.set_files(files=[{'name': 'contacts.vcf', 'mimeType': 'text/vcard', 'buffer': VCF.encode()}]); pg.wait_for_selector('#oftVcardDialog[open]')
        items = pg.inner_text('#oftVcardItems')
        check('Åkerby Films' in items and 'Omar Haddad' in items and 'Grants manager' in items, '%s: reads Apple, Google and Outlook cards' % tool)
        boxes = pg.locator('#oftVcardItems input')
        if tool == 'funder-crm':
            check('1 already in this project' in pg.inner_text('#oftVcardIntro') and not boxes.nth(0).is_checked() and 'Already in Riverbend Documentary Fund' in items and 'Adds Prairie Arts Council as a new funder' in items,
                  'matches a contact already in the project, and leaves it unticked')
            boxes.nth(0).check()
        if tool == 'subject-tracker':
            check(not boxes.nth(3).is_checked() and 'Already a subject as Ruth Hammond' in items, 'matches a subject by name')
            boxes.nth(3).check()
        n = pg.locator('#oftVcardItems input:checked').count()
        check(pg.inner_text('#oftVcardAdd') == 'Add %d contacts' % n, '%s: the button counts the contacts' % tool)
        pg.click('#oftVcardAdd'); pg.wait_for_timeout(200)
        data = saved_project(pg, fake)
        recs = data[key]
        if tool == 'subject-tracker':
            omar = next(x for x in recs if x['name'] == 'Omar Haddad')
            ruth = next(x for x in recs if x['name'] == 'Ruth Hammond')
            check(len(recs) == len(original[key]) + 3 and omar['about'] == 'Grants manager, Prairie Arts Council' and omar['status'] == 'researching' and omar['notes'] == 'Met at the spring forum, interested in rivers'
                  and ruth['email'] == 'ruth@example.org' and ruth['about'] == next(x for x in original[key] if x['name'] == 'Ruth Hammond')['about'], 'subjects are added, and one already here only gets what it was missing')
        else:
            prairie = next(x for x in recs if x['name'] == 'Prairie Arts Council')
            c = prairie['contacts'][0]
            check(c['name'] == 'Omar Haddad' and c['email'] == 'omar@example.net' and c.get('beat' if tool == 'press-list' else 'title') == 'Grants manager' and prairie['type'] == 'other'
                  and any(x['name'] == 'Åkerby Films' for x in recs) and any(x['name'] == 'Ruth Hammond' and x['contacts'][0]['email'] == 'ruth@example.org' for x in recs), '%s: contacts join their organization, added when new' % tool)
            if tool == 'funder-crm':
                riv = next(x for x in recs if x['id'] == 'funder-riverbend')
                was = next(x for x in original[key] if x['id'] == 'funder-riverbend')
                check(len(riv['contacts']) == len(was['contacts']) and riv['contacts'][0]['phone'] == '+1 555 0100' and riv['contacts'][0]['title'] == was['contacts'][0]['title'], 'a contact already here gets only what it was missing')
        check(not errs, '%s: no page errors %s' % (tool, errs))
        ctx.close()


def test_subject_tracker(browser, fake):
    ctx, pg, errs = new_page(browser, 'subject-tracker', fake)
    open_sample(pg, fake)
    check(pg.locator('#rows .row').count() == 5 and 'Agreed 2' in pg.inner_text('#filters'), 'lists subjects with counts by access')
    pg.click('[data-filter="declined"]')
    check(pg.locator('#rows .row').count() == 1 and 'Office of the mayor' in pg.inner_text('#rows'), 'filters by access status')
    pg.click('[data-filter="all"]'); pg.fill('#search', 'diary')
    check(pg.locator('#rows .row').count() == 1, 'search finds subjects by notes')
    pg.fill('#search', '')

    pg.click('#addBtn'); pg.fill('#f-name', 'Ida Fenn'); pg.fill('#f-about', 'Ran the sandbag line in 1993')
    pg.select_option('#f-status', 'in-conversation'); pg.fill('#f-next', '2020-01-02'); pg.fill('#f-nextNote', 'Send the release')
    pg.fill('#logNote', 'Met at the library'); pg.click('#logAddBtn')
    check('Met at the library' in pg.inner_text('#log'), 'logs a contact in the editor')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    first = pg.locator('#rows .row').first.inner_text()
    check('Ida Fenn' in first and 'overdue' in first and 'Ida Fenn' in pg.inner_text('#dueList'), 'an overdue follow-up comes first and is listed as due')

    pg.click('[data-edit="subject-clerk"]'); pg.select_option('#f-status', 'agreed'); pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check('Agreed, not in the project yet' in pg.inner_text('#rows'), 'flags agreed subjects not in the project')
    pg.click('[data-person="subject-clerk"]'); pg.wait_for_timeout(200)
    check('Agreed, not in the project yet' not in pg.inner_text('#rows'), 'adds an agreed subject to the project')

    with pg.expect_download() as d:
        pg.click('#csvBtn')
    lines = list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
    check(lines[1][0] == 'Ida Fenn' and len(lines) == 7, 'CSV lists subjects, follow-ups first')

    if fake:
        pg.click('#saveBtn'); pg.wait_for_timeout(300)
        data = json.loads(pg.evaluate('window.__file.text'))
    else:
        with pg.expect_download() as d:
            pg.click('#saveBtn')
        data = json.loads(open(d.value.path(), encoding='utf-8').read())
    doris = next(p for p in data['people'] if p['name'] == 'Doris Kemp')
    clerk = next(s for s in data['subjects'] if s['id'] == 'subject-clerk')
    ida = next(s for s in data['subjects'] if s['name'] == 'Ida Fenn')
    check(clerk['personId'] == doris['id'] and doris.get('onCamera') is True and doris.get('phone') == '555-0142' and doris.get('roles') == ['Interview subject'],
          'the new person is saved with their contact details, on camera')
    check(ida.get('log') == [{'date': ida['lastContact'], 'note': 'Met at the library'}] and ida['nextFollowUp'] == '2020-01-02', 'the contact log and follow-up are saved')
    original = json.loads(sample)
    check(data.get('credits') == original['credits'] and data.get('supers') == original['supers'] and data['contracts'] == original['contracts'], "other tools' data is unchanged")
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_research_log(browser, fake):
    ctx, pg, errs = new_page(browser, 'research-log', fake)
    open_sample(pg, fake)
    check(pg.locator('#rows .row').count() == 4 and 'Research sources 2' in pg.inner_text('#tab-research'), 'shows archival leads, with research sources on their own tab')
    check('In the clearance log: Licensed' in pg.inner_text('#rows'), "shows a linked lead's clearance status")
    pg.click('#tab-research')
    check('Corps of Engineers' in pg.inner_text('#rows') and 'Flood of 1965' not in pg.inner_text('#rows'), 'switches to research sources')
    check('Used in shot 1C' in pg.inner_text('#rows'), 'a source shows the shots that use it, from the shot list')
    pg.click('#tab-archival')
    pg.select_option('#statusFilter', 'screener-received')
    check(pg.locator('#rows .row').count() == 1, 'filters by status')
    pg.select_option('#statusFilter', '')

    pg.click('[data-edit="source-sandbag"]'); pg.select_option('#f-status', 'ready-to-license'); pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check('Ready, not in the clearance log yet' in pg.inner_text('#rows'), 'flags a ready lead not in the clearance log')
    pg.click('[data-send="source-sandbag"]'); pg.wait_for_timeout(200)
    check('Ready, not in the clearance log yet' not in pg.inner_text('#rows') and pg.inner_text('#rows').count('In the clearance log') == 3, 'sends a lead to the clearance log')

    pg.click('#addBtn'); pg.fill('#f-title', 'Levee construction stills'); pg.fill('#f-cost', '-5'); pg.click('#editorSubmit'); pg.wait_for_timeout(100)
    check(pg.is_visible('#editor'), 'a negative cost is refused')
    pg.fill('#f-cost', '200'); pg.select_option('#f-type', 'Archival still'); pg.fill('#f-archive', 'State archives'); pg.click('#sendBtn'); pg.wait_for_timeout(200)
    check('Levee construction stills' in pg.inner_text('#rows') and '4 sent to the clearance log' in pg.inner_text('#totals'), 'a new source can be sent straight from the editor')

    pg.click('#tab-research'); pg.click('[data-edit="source-army-report"]')
    check(pg.is_visible('#f-author'), 'research sources have author and date fields')
    pg.fill('#f-author', 'US Army Corps of Engineers'); pg.fill('#f-published', '1966'); pg.fill('#f-archive', 'Government Printing Office'); pg.click('#editorSubmit'); pg.wait_for_timeout(100)
    pg.click('#citeBtn')
    cites = pg.inner_text('#citeList')
    check('US Army Corps of Engineers. Corps of Engineers post-flood report, 1966. Government Printing Office, 1966. Call number TC423 .R5 1966.' in cites and cites.index('The River Keeps') < cites.index('US Army'), 'lists research sources as Chicago citations, sorted without a leading "The"')
    pg.select_option('#citeStyle', 'apa')
    check('US Army Corps of Engineers. (1966). Corps of Engineers' in pg.inner_text('#citeList') and '(n.d.)' in pg.inner_text('#citeList'), 'switches to APA')
    pg.select_option('#citeStyle', 'mla')
    check('“Corps of Engineers post-flood report, 1966.”' in pg.inner_text('#citeList') and '"The River Keeps Its Own" newspaper series.' in pg.inner_text('#citeList'), 'switches to MLA without doubling quotation marks')
    with pg.expect_download() as d:
        pg.click('#citeDownload')
    check(open(d.value.path(), encoding='utf-8').read().count('\n\n') == 1 and d.value.suggested_filename.endswith('-citations-mla.txt'), 'downloads the citations as text')
    pg.click('#citeClose'); pg.click('#tab-archival')
    with pg.expect_download() as d:
        pg.click('#csvBtn')
    lines = list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
    check(len(lines) == 8 and lines[0][0] == 'Log' and any(r[1] == 'Levee construction stills' and r[13] == 'Not started' for r in lines), 'CSV lists every source with its clearance status')

    if fake:
        pg.click('#saveBtn'); pg.wait_for_timeout(300)
        data = json.loads(pg.evaluate('window.__file.text'))
    else:
        with pg.expect_download() as d:
            pg.click('#saveBtn')
        data = json.loads(open(d.value.path(), encoding='utf-8').read())
    sandbag = next(s for s in data['sources'] if s['id'] == 'source-sandbag')
    el = next(e for e in data['thirdPartyElements'] if e['id'] == sandbag.get('elementId'))
    check(el['description'] == 'Sandbag line on Front Street, 1993' and el['type'] == 'Archival still' and el['status'] == 'not-started'
          and el['rightsHolder'] == 'Riverside Public Library' and el['cost'] == 75 and 'Box 31, folder 7' in el['source'], 'the sent element carries the lead\'s details')
    new = next(s for s in data['sources'] if s.get('title') == 'Levee construction stills')
    check(new.get('cost') == 200 and new.get('status') == 'ready-to-license' and new.get('elementId'), 'the new source is saved, linked and ready')
    original = json.loads(sample)
    check(data['people'] == original['people'] and data.get('credits') == original['credits'] and data['contracts'] == original['contracts']
          and [e for e in data['thirdPartyElements'] if e['id'].startswith('sample-')] == original['thirdPartyElements'], "other tools' data is unchanged")
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_comps_tracker(browser, fake):
    ctx, pg, errs = new_page(browser, 'comps-tracker', fake)
    open_sample(pg, fake)
    rows = pg.inner_text('#rows')
    check(pg.locator('#rows .row').count() == 3 and rows.count('No source') == 1, 'lists comps and flags a figure without a source')
    pg.click('[data-tag="subjectTags:floods"]')
    check(pg.locator('#rows .row').count() == 2, 'filters by tag')
    pg.click('[data-tag="subjectTags:floods"]')
    check('Fewer than three comps' in pg.inner_text('#checks') and 'without a source' in pg.inner_text('#checks'), 'checks the comps page before the pitch')
    pg.check('[data-pitch="comp-ledger"]'); pg.wait_for_timeout(100)
    check('Fewer than three' not in pg.inner_text('#checks') and 'more than seven years old' in pg.inner_text('#checks'), 'picking a comp updates the checks')

    pg.click('[data-edit="comp-seawall"]')
    pg.locator('#figRows .fig-source').first.fill('Fictional box office tracker, 2022')
    pg.click('#addFigBtn'); pg.locator('#figRows .fig-label').last.fill('Budget'); pg.locator('#figRows .fig-amount').last.fill('$600,000')
    pg.fill('#f-style', 'archival-led, essay')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check(pg.inner_text('#rows').count('No source') == 1 and 'Style: essay' in pg.inner_text('#rows'), 'adds a figure and a tag; the new unsourced figure is flagged')

    pg.click('#printBtn'); pg.wait_for_timeout(200)
    report = pg.inner_text('#report')
    check('$210,000' in report and 'Fictional box office tracker, 2022' in report and '$600,000' not in report and 'Ledger of the Low Water' in report, 'the comps page lists picked comps with sourced figures only')

    with pg.expect_download() as d:
        pg.click('#csvBtn')
    lines = list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
    check(lines[1][0] == 'Backwater Hymnal' and 'Budget: $600,000 (no source)' in lines[2][7], 'CSV lists comps newest first with their figures')

    if fake:
        pg.click('#saveBtn'); pg.wait_for_timeout(300)
        data = json.loads(pg.evaluate('window.__file.text'))
    else:
        with pg.expect_download() as d:
            pg.click('#saveBtn')
        data = json.loads(open(d.value.path(), encoding='utf-8').read())
    seawall = next(c for c in data['comps'] if c['id'] == 'comp-seawall')
    ledger = next(c for c in data['comps'] if c['id'] == 'comp-ledger')
    check(seawall['figures'][1] == {'label': 'Budget', 'amount': '$600,000'} and seawall['styleTags'] == ['archival-led', 'essay'] and ledger.get('inPitch') is True, 'comps are saved')
    original = json.loads(sample)
    check(data['people'] == original['people'] and data.get('sources') == original['sources'] and data['thirdPartyElements'] == original['thirdPartyElements'], "other tools' data is unchanged")
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_treatment_builder(browser, fake):
    ctx, pg, errs = new_page(browser, 'treatment-builder', fake)
    open_sample(pg, fake)
    check(pg.input_value('#t-logline').startswith('When the river') and '25 / 50' in pg.inner_text('#outline'), 'opens the treatment with word counts')
    pg.fill('#t-logline', ' '.join(['word'] * 55)); pg.wait_for_timeout(100)
    check('5 over' in pg.inner_text('#wc-logline') and 'over' in pg.get_attribute('#wc-logline', 'class'), 'flags a section over its target')
    pg.fill('[data-target="logline"]', '60'); pg.wait_for_timeout(100)
    check('55 of 60 words' in pg.inner_text('#wc-logline'), 'targets can be changed')
    pg.select_option('[data-unit="logline"]', 'characters'); pg.wait_for_timeout(100)
    check('274 of 300 characters' in pg.inner_text('#wc-logline'), 'a section can count characters instead of words')
    pg.select_option('[data-unit="logline"]', 'words'); pg.wait_for_timeout(100)
    pg.fill('[data-target="logline"]', '60'); pg.wait_for_timeout(100)

    pg.click('[data-insert="team"]'); pg.wait_for_timeout(100)
    team = pg.input_value('#t-team')
    check('Director: Lena Ward' in team and 'Ruth Hammond' not in team, 'adds the crew, not the subjects, to the team section')
    pg.click('[data-insert="subjects"]'); pg.wait_for_timeout(100)
    subj = pg.input_value('#t-subjects')
    check('Daniel Okafor' in subj and 'Marcus Bell' in subj and 'Doris Kemp' in subj and subj.count('Ruth Hammond') == 1, 'adds missing subjects from the project and subject tracker, without repeats')

    pg.click('[data-compare="version-grant-draft"]'); pg.wait_for_timeout(200)
    body = pg.inner_html('#compareBody')
    check('<del>' in body and '<ins>' in body and 'Empty in both.' in pg.inner_text('#compareBody'), 'compares the current text with a saved version')
    pg.click('#compareClose')
    pg.fill('#versionLabel', 'Before the edit'); pg.click('#saveVersionBtn'); pg.wait_for_timeout(100)
    pg.fill('#t-access', 'Changed access text.'); pg.wait_for_timeout(100)
    pg.click('[data-compare]')
    check('Changes since "Before the edit"' in pg.inner_text('#compareTitle') and '1 section changed' in pg.inner_text('#compareLead'), 'a new version compares against later edits')
    pg.once('dialog', lambda d: d.accept())
    pg.click('#restoreVersionBtn'); pg.wait_for_timeout(200)
    check(pg.input_value('#t-access').startswith('Ruth has agreed'), 'goes back to a saved version')

    with pg.expect_download() as d:
        pg.click('#mdBtn')
    md = open(d.value.path(), encoding='utf-8').read()
    check(md.startswith('# The River Keeps') and '## Team' in md and '## Long synopsis' not in md, 'Markdown export has filled sections only')
    with pg.expect_download() as d:
        pg.click('#txtBtn')
    check('ACCESS\n\nRuth has agreed' in open(d.value.path(), encoding='utf-8').read(), 'plain text export')

    if fake:
        pg.click('#saveBtn'); pg.wait_for_timeout(300)
        data = json.loads(pg.evaluate('window.__file.text'))
    else:
        with pg.expect_download() as d:
            pg.click('#saveBtn')
        data = json.loads(open(d.value.path(), encoding='utf-8').read())
    t = data['treatment']
    check(t['targets'] == {'shortSynopsis': 100, 'logline': 60} and len(t['versions']) == 2 and 'Lena Ward' in t['sections']['team'], 'sections, targets and versions are saved')
    original = json.loads(sample)
    check(data['people'] == original['people'] and data.get('subjects') == original['subjects'] and data.get('credits') == original['credits'], "other tools' data is unchanged")
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_pitch_deck(browser, fake):
    import base64
    ctx, pg, errs = new_page(browser, 'pitch-deck', fake)
    open_sample(pg, fake)
    check(pg.locator('#deck .slide-wrap').count() == 8 and '7 slides, 1 left out' in pg.inner_text('#count'), 'opens the deck, with one slide left out')
    deck = pg.inner_text('#deck')
    check('Lena Ward' in deck and 'Backwater Hymnal' in deck and 'Fictional trade report' in deck, 'team and comps slides come from the project')

    png = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAFklEQVR4nGP8z8DAwMDAxMDAwMDAAAANHQEDK+mmyAAAAABJRU5ErkJggg==')
    pg.set_input_files('#imgInput', files=[{'name': 'still.png', 'mimeType': 'image/png', 'buffer': png}])
    pg.wait_for_function("document.querySelectorAll('#imgs figure').length === 4")
    check(pg.locator('#imgs figure').count() == 4, 'adds an image from the computer')

    pg.click('#addBtn'); pg.select_option('#f-kind', 'image'); pg.fill('#f-body', 'The levee at dawn')
    pg.locator('#pickImgs input').nth(0).check(); pg.locator('#pickImgs input').nth(1).check()
    pg.click('#editorSubmit'); pg.wait_for_timeout(100)
    check(pg.is_visible('#editor') and 'one image' in pg.inner_text('#pickHint'), 'a full-page image slide takes one image')
    pg.locator('#pickImgs input').nth(0).uncheck(); pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check(pg.locator('#deck .slide-wrap').count() == 9 and 'The levee at dawn' in pg.inner_text('#deck'), 'adds a full-page image slide')
    pg.click('[data-up="8"]'); pg.wait_for_timeout(100)
    check('Full-page image' in pg.locator('#deck .slide-wrap').nth(7).inner_text(), 'moves a slide')

    pg.click('#addBtn'); pg.select_option('#f-kind', 'video'); pg.fill('#f-heading', 'Watch the trailer')
    pg.fill('#f-link', 'https://example.com/trailer'); pg.fill('#f-password', 'levee'); pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check('https://example.com/trailer' in pg.inner_text('#deck') and 'Password: levee' in pg.inner_text('#deck') and pg.locator('#deck a').count() == 0, 'adds a trailer slide with its link and password, not clickable in the editor')
    pg.select_option('#themeSel', 'night'); pg.select_option('#fontSel', 'modern'); pg.wait_for_timeout(100)
    bg = pg.evaluate("getComputedStyle(document.querySelector('#deck .slide')).backgroundColor")
    font = pg.evaluate("getComputedStyle(document.querySelector('#deck .s-h, #deck .s-name')).fontFamily")
    check(bg == 'rgb(21, 24, 31)' and 'Helvetica' in font, 'themes and fonts change the slides %s %s' % (bg, font))
    pg.evaluate("const i = document.getElementById('accentIn'); i.value = '#20242c'; i.dispatchEvent(new Event('change', { bubbles: true }))"); pg.wait_for_timeout(100)
    check('hard to read' in pg.inner_text('#accentHint') and pg.is_visible('#accentReset'), 'warns about an accent color without enough contrast')
    pg.click('#accentReset'); pg.wait_for_timeout(100)
    check(pg.inner_text('#accentHint') == '' and pg.input_value('#accentIn') == '#e2b86b', "goes back to the theme's accent")
    pg.check('input[name=size][value=letter]'); pg.click('#printBtn'); pg.wait_for_timeout(200)
    check(pg.locator('#report a[href="https://example.com/trailer"]').count() == 1, 'the trailer link is clickable when printed')
    check(pg.locator('#report .slide').count() == 9 and '11in 8.5in' in pg.inner_text('#pageSize'), 'prints the slides that aren\'t left out, at letter size')

    if fake:
        pg.click('#saveBtn'); pg.wait_for_timeout(300)
        data = json.loads(pg.evaluate('window.__file.text'))
    else:
        with pg.expect_download() as d:
            pg.click('#saveBtn')
        data = json.loads(open(d.value.path(), encoding='utf-8').read())
    d = data['pitchDeck']
    new = d['images'][-1]
    check(d.get('theme') == 'night' and d.get('font') == 'modern' and 'accent' not in d and d['slides'][-1].get('link') == 'https://example.com/trailer' and d['slides'][-1].get('password') == 'levee', 'the look and the trailer slide are saved')
    check(d['size'] == 'letter' and new['name'] == 'still.png' and new['data'].startswith('data:image/jpeg;base64,') and d['slides'][7]['kind'] == 'image' and d['slides'][7]['imageIds'] == [d['images'][1]['id']],
          'size, images and slides are saved')
    original = json.loads(sample)
    check(data['people'] == original['people'] and data.get('comps') == original['comps'] and data.get('treatment') == original['treatment'], "other tools' data is unchanged")
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

    # Starting from the project, on the sample without a deck.
    ctx, pg, errs = new_page(browser, 'pitch-deck', False)
    bare = json.loads(sample); bare.pop('pitchDeck')
    pg.set_input_files('#fileInput', files=[{'name': 'bare.oft.json', 'mimeType': 'application/json', 'buffer': json.dumps(bare).encode()}])
    pg.wait_for_function("document.getElementById('filmMeta').textContent.trim() !== ''")
    pg.click('#draftBtn'); pg.wait_for_timeout(200)
    deck = pg.inner_text('#deck')
    check(pg.locator('#deck .slide-wrap').count() == 8 and 'flood diary' in deck and 'Riverside has flooded' in deck and '[What you' in deck, 'drafts slides from the treatment and project')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def saved_project(pg, fake):
    if fake:
        pg.click('#saveBtn'); pg.wait_for_timeout(300)
        return json.loads(pg.evaluate('window.__file.text'))
    with pg.expect_download() as d:
        pg.click('#saveBtn')
    return json.loads(open(d.value.path(), encoding='utf-8').read())

def test_grant_calendar(browser, fake):
    ctx, pg, errs = new_page(browser, 'grant-calendar', fake)
    pg.clock.set_fixed_time('2026-11-01T09:00:00')  # deadlines and reminders count from today
    open_sample(pg, fake)
    names = [t.split('\n')[0] for t in pg.locator('#rows .row .nm').all_inner_texts()]
    check(names == ['Riverbend Documentary Fund', 'Prairie State Arts Board', 'Northern Light Media Foundation', 'Eastgate Film Initiative', 'Riverside County Heritage Trust'],
          'open applications first by deadline, then waiting, then decided %s' % names)
    north = pg.inner_text('[data-id="grant-northlight"]')
    check('3 of 5 materials ready' in pg.inner_text('[data-id="grant-riverbend"]') and '3 answers from the library' in north and 'Decision expected' in north, 'rows show materials, linked answers and the decision date')
    pg.click('[data-filter="submitted"]')
    check(pg.locator('#rows .row').count() == 1, 'filters by status')
    pg.click('[data-filter="all"]')
    check('$25,000' in pg.inner_text('#stats') and '$7,500' in pg.inner_text('#stats'), 'adds up what is waiting and what was awarded')

    pg.click('#calViewBtn')
    pg.click('#thisMonth')
    now = datetime.date(2026, 11, 1)
    steps = (2027 * 12 + 1) - (now.year * 12 + now.month - 1)
    for _ in range(abs(steps)):
        pg.click('#nextMonth' if steps > 0 else '#prevMonth')
    check('2027' in pg.inner_text('#calTitle') and pg.locator('#calGrid [data-edit="grant-riverbend"]').count() == 1, 'the calendar shows a deadline on its day')
    pg.click('#calGrid [data-edit="grant-riverbend"]')
    check(pg.is_visible('#editor'), 'clicking a deadline in the calendar opens the grant')
    pg.locator('#matRows .mat-done').nth(2).check()
    pg.click('#addMatBtn'); pg.locator('#matRows .mat-name').last.fill('Fiscal sponsor letter')
    pg.check('#answers [data-version="version-synopsis-350c"]')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    pg.click('#listViewBtn')
    check('4 of 6 materials ready' in pg.inner_text('[data-id="grant-riverbend"]') and '1 answer from the library' in pg.inner_text('[data-id="grant-riverbend"]'), 'ticks materials, adds one and links an answer')

    pg.click('#addBtn')
    pg.fill('#f-funder', 'Test Fund'); pg.fill('#f-deadline', '2027-03-03')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    names = [t.split('\n')[0] for t in pg.locator('#rows .row .nm').all_inner_texts()]
    check(names[:3] == ['Riverbend Documentary Fund', 'Test Fund', 'Prairie State Arts Board'] and '0 of 4 materials ready' in pg.inner_text('#rows'), 'a new grant starts with the usual materials and sorts by deadline')
    check(not pg.is_visible('#oftReminders'), 'no reminders when nothing is close')
    soon = (datetime.date(2026, 11, 1) + datetime.timedelta(days=5)).isoformat()
    pg.click('[data-id="grant-prairie-arts"] [data-edit]'); old_deadline = pg.input_value('#f-deadline'); pg.fill('#f-deadline', soon); pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check(pg.is_visible('#oftReminders') and 'Prairie State Arts Board: Media artist grant is due in 5 days' in pg.inner_text('#oftReminders'), 'reminds you of a deadline coming up')
    pg.click('[data-rem-dismiss]'); pg.wait_for_timeout(200)
    check(not pg.is_visible('#oftReminders'), 'dismisses a reminder')
    pg.click('[data-id="grant-prairie-arts"] [data-edit]'); pg.select_option('#f-remind', '3'); pg.fill('#f-deadline', (datetime.date(2026, 11, 1) - datetime.timedelta(days=2)).isoformat()); pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check("deadline was" in pg.inner_text('#oftReminders'), 'a dismissed reminder comes back when the date changes, and a passed deadline is flagged')
    pg.click('[data-rem-open]'); pg.wait_for_timeout(100)
    check(pg.is_visible('#editor') and pg.input_value('#f-funder') == 'Prairie State Arts Board', 'a reminder opens its grant')
    pg.fill('#f-deadline', old_deadline); pg.click('#editorSubmit'); pg.wait_for_timeout(200)

    with pg.expect_download() as d:
        pg.click('#listSaveBtn')
    shared = json.loads(open(d.value.path(), encoding='utf-8').read())
    check(shared['format'] == 'oft-list' and shared['kind'] == 'funders' and len(shared['items']) == 6 and shared['items'][0]['usualDeadline'] == '02-12' and 'notes' not in shared['items'][0], 'saves a funder list with usual deadlines')
    with pg.expect_file_chooser() as fc:
        pg.click('#listOpenBtn')
    fc.value.set_files(str(root / 'samples/shared-funder-list.json')); pg.wait_for_selector('#oftListDialog[open]')
    check(pg.locator('#oftListItems input:disabled').count() == 1 and pg.locator('#oftListItems input:checked').count() == 2 and 'Lakeshore' in pg.inner_text('#oftListItems'), 'opens a shared list to pick from, marking funders already in the project')
    pg.locator('#oftListItems input').nth(2).uncheck(); pg.click('#oftListAdd'); pg.wait_for_timeout(200)
    check('Lakeshore Story Foundation' in pg.inner_text('#rows') and 'Tri-County' not in pg.inner_text('#rows'), 'adds the picked funders as grants to research')


    with pg.expect_download() as d:
        pg.click('#icsBtn')
    raw = open(d.value.path(), 'rb').read()
    lines = raw.decode('utf-8').split('\r\n')
    check(raw.count(b'BEGIN:VEVENT') == 6 and b'Eastgate' not in raw and b'DTSTART;VALUE=DATE:20270212' in raw and raw.count(b'TRIGGER:-P14D') == 3 and raw.count(b'TRIGGER:-P3D') == 1,
          'calendar file has every deadline but the declined one, with reminders for open applications')
    check(lines[0] == 'BEGIN:VCALENDAR' and all(len(l.encode()) <= 75 for l in lines) and b'\n' not in raw.replace(b'\r\n', b''), 'calendar file lines are folded and end in CRLF')

    with pg.expect_download() as d:
        pg.click('#csvBtn')
    rows = list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
    check(rows[0][0] == 'Funder' and rows[1][0] == 'Riverbend Documentary Fund' and rows[1][15] == 'Short synopsis (350 characters)', 'CSV lists grants with the answers used')

    pg.click('[data-edit="grant-eastgate"]'); pg.click('#deleteBtn'); pg.wait_for_timeout(200)
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    check('Test Fund' in pg.inner_text('#report') and 'Eastgate' not in pg.inner_text('#report'), 'prints the list')
    data = saved_project(pg, fake)
    rb = next(g for g in data['grants'] if g['id'] == 'grant-riverbend')
    lake = next(g for g in data['grants'] if g.get('funder') == 'Lakeshore Story Foundation')
    check(lake['status'] == 'researching' and lake['deadline'].endswith('-05-15') and lake['deadline'] >= datetime.date(2026, 11, 1).isoformat() and [m['name'] for m in lake['materials']] == ['Narrative', 'Budget', 'Treatment'], 'a funder from a list gets its next deadline and materials')
    check(len(data['grants']) == 6 and rb['materials'][2] == {'name': 'Work sample, 10 minutes', 'done': True} and rb['materials'][-1] == {'name': 'Fiscal sponsor letter'}, 'grants are saved')
    versions = {v['id']: v for a in data['narratives'] for v in a['versions']}
    check({'grantId': 'grant-riverbend'}.items() <= versions['version-synopsis-350c']['uses'][0].items(), 'the linked answer is recorded on the library version')
    check(versions['version-logline-150c']['uses'][0] == {'funder': 'Eastgate Film Initiative: Development lab', 'date': '2026-05-29'}, 'removing a grant keeps the record of what was sent, by funder name')
    original = json.loads(sample)
    check(data['people'] == original['people'] and data['treatment'] == original['treatment'] and data['comps'] == original['comps'], "other tools' data is unchanged")
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_narrative_library(browser, fake):
    ctx, pg, errs = new_page(browser, 'narrative-library', fake)
    open_sample(pg, fake)
    check(pg.locator('#rows .row').count() == 4 and '1 version over the limit' in pg.inner_text('#count') and '379 of 350 characters, 29 over' in pg.inner_text('#rows'), 'lists answers and flags a version over its limit')
    check('Northern Light Media Foundation' in pg.inner_text('#sentList'), 'shows what was sent recently')

    pg.click('[data-edit="narrative-synopsis"]')
    box = pg.locator('[data-vid="version-synopsis-350c"]')
    box.locator('.v-text').fill('A schoolteacher, a levee man and a grandson remember three floods as the river rises again.')
    check('of 350 characters' in box.locator('.v-count').inner_text() and 'over' not in box.locator('.v-count').inner_text(), 'counts as you type')
    pg.click('#addVersionBtn')
    new = pg.locator('#versions .v-edit').last
    new.locator('.v-limit').fill('20')
    check('69 of 20 words, 49 over' in new.locator('.v-count').inner_text(), 'a new version starts from the longest text and shows how far over it is')
    new.locator('.v-text').fill('A town remembers three floods.')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check('over the limit' not in pg.inner_text('#count') and '5 of 20 words' in pg.inner_text('#rows'), 'saves the edited and the new version')

    check(pg.is_visible('#treatmentBtn'), 'offers sections of the treatment not in the library yet')
    pg.click('#treatmentBtn'); pg.wait_for_timeout(200)
    check(pg.locator('#rows .row').count() == 5 and 'Access' in pg.inner_text('#rows') and not pg.is_visible('#treatmentBtn'), 'adds them from the treatment')

    pg.click('#addBtn')
    pg.fill('#f-title', 'Budget narrative')
    pg.locator('#versions .v-limit').first.fill('250'); pg.locator('#versions .v-text').first.fill('We are raising the last third of the budget.')
    pg.click('#addVersionBtn'); pg.locator('#versions .v-limit').nth(1).fill('250'); pg.locator('#versions .v-lang').nth(1).fill('Spanish')
    pg.locator('#versions .v-text').nth(1).fill('Estamos recaudando el último tercio del presupuesto.')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check('9 of 250 words' in pg.inner_text('#rows') and '250 words, Spanish' in pg.inner_text('#rows'), 'adds an answer, with a version in another language')

    pg.click('#setBtn')
    pg.select_option('#setLang', 'Spanish')
    one_language = pg.locator('#setList .set-row').count() == 1
    pg.select_option('#setList [data-answer]', index=1)
    check(one_language and 'Estamos' in pg.input_value('#setOut'), 'picks answers in one language')
    pg.select_option('#setList [data-answer]', ''); pg.select_option('#setLang', '')
    pg.select_option('#setGrant', 'grant-riverbend')
    pg.fill('#setList [data-prompt="narrative-impact"]', 'What change do you hope to see?')
    pg.select_option('#setList [data-answer="narrative-logline"]', 'version-logline-25w')
    pg.select_option('#setList [data-answer="narrative-impact"]', 'version-impact-150w')
    out = pg.input_value('#setOut')
    check(out.startswith('Logline (25 words)\n\nWhen the river') and 'Impact statement (150 words)\nWhat change do you hope to see?' in out, "pulls together the picked versions for one application, with the funder's question")
    pg.click('#setCopyBtn'); pg.wait_for_timeout(200)
    check('Copied' in pg.inner_text('#toast'), 'copies the set')
    with pg.expect_download() as d:
        pg.click('#setTxtBtn')
    check(d.value.suggested_filename.endswith('riverbend-documentary-fund.txt') and 'Impact statement (150 words)' in open(d.value.path(), encoding='utf-8').read(), 'downloads the set as text')
    pg.fill('#setDate', '2027-02-10')
    pg.click('#setRecordBtn'); pg.wait_for_timeout(200)
    pg.select_option('#setList [data-answer="narrative-logline"]', 'version-logline-150c')
    pg.click('#setRecordBtn'); pg.wait_for_timeout(200)
    pg.select_option('#setGrant', '')
    pg.fill('#setFunder', 'Station pitch')
    pg.select_option('#setList [data-answer="narrative-bio-ana"]', 'version-bio-ana-50w')
    pg.click('#setRecordBtn'); pg.wait_for_timeout(200)
    pg.click('#setClose')
    check('Station pitch' in pg.inner_text('#sentList'), 'notes a set sent to a funder outside the grant calendar')

    with pg.expect_download() as d:
        pg.click('#csvBtn')
    rows = list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
    check(rows[0][:3] == ['Answer', 'Version', 'Limit'] and len(rows) == 1 + 10 and any(r[0] == 'Logline' and 'Riverbend Documentary Fund' in r[9] for r in rows), 'CSV lists every version with where it was sent')
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    check('Budget narrative' in pg.inner_text('#report') and 'Access' in pg.inner_text('#report'), 'prints every answer')

    data = saved_project(pg, fake)
    versions = {v['id']: v for a in data['narratives'] for v in a['versions']}
    rb = lambda vid: [u for u in versions[vid].get('uses', []) if u.get('grantId') == 'grant-riverbend']
    check(rb('version-logline-150c') == [{'grantId': 'grant-riverbend', 'date': '2027-02-10'}] and rb('version-logline-25w') == [] and len(rb('version-impact-150w')) == 1,
          'one version of each answer per application: sending another length replaces the first')
    check(versions['version-bio-ana-50w']['uses'] == [{'funder': 'Station pitch', 'date': '2027-02-10'}], 'a funder outside the calendar is saved by name')
    check(rb('version-impact-150w')[0].get('prompt') == 'What change do you hope to see?', "the funder's question is saved with the application")
    budget = next(a for a in data['narratives'] if a['title'] == 'Budget narrative')
    check([v.get('language') for v in budget['versions']] == [None, 'Spanish'], 'saves the language of each version')
    check(versions['version-synopsis-350c']['updated'] != '2026-10-20' and versions['version-synopsis-100w']['updated'] == '2026-09-15', 'only changed versions get a new date')
    original = json.loads(sample)
    check(data['grants'] == original['grants'] and data['treatment'] == original['treatment'] and data['people'] == original['people'], "other tools' data is unchanged")
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def budget_grand(b):
    fr = {f['id']: f['percent'] for f in b['fringes']}
    sub = lambda l: round(l.get('quantity', 0) * l.get('multiplier', 1) * l.get('rate', 0), 2)
    direct = sum(sub(l) for l in b['lines'])
    fringe = sum(round(sub(l) * fr[l['fringeId']] / 100, 2) for l in b['lines'] if l.get('fringeId'))
    subtotal = direct + fringe
    return round(subtotal + sum(round(subtotal * m['percent'] / 100, 2) for m in b['markups']), 2)

def test_budget(browser, fake):
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'budget', fake)
    open_sample(pg, fake)
    grand = budget_grand(original['budget'])
    check('${:,.0f}'.format(grand) in pg.inner_text('#topSheet') and 'Payroll taxes 12%' in pg.inner_text('#topSheet'), 'the top sheet adds up lines, fringes and percentages')
    qty = pg.locator('[data-line="line-3000-16"] [data-k="quantity"]')
    qty.fill('32')
    check('$78,848.00' in pg.inner_text('[data-line="line-3000-16"] [data-tot]') and pg.evaluate("document.activeElement.dataset.k") == 'quantity', 'a line total updates as you type, keeping your place')
    pg.click('[data-addline="account-2300"]')
    check(pg.evaluate("document.activeElement.dataset.k") == 'description', 'adding a line puts the cursor in it')
    row = pg.locator('[data-acct="account-2300"] .ln').last
    row.locator('[data-k="description"]').fill('Permit fees'); row.locator('[data-k="rate"]').fill('450')
    row.locator('[data-k="fringeId"]').select_option('fringe-payroll')
    check('$504.00' in row.locator('[data-tot]').inner_text(), 'a new line picks up its fringe')
    pg.click('#addBtn')
    pg.fill('#f-code', '4300'); pg.fill('#f-name', 'Impact campaign'); pg.select_option('#f-section', 'other')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check('4300 Impact campaign' in pg.inner_text('#topSheet'), 'adds an account')
    pg.click('#ratesBtn')
    pg.locator('#markRows .r-pct').first.fill('5')
    pg.click('#ratesSubmit'); pg.wait_for_timeout(200)
    check('Contingency 5%' in pg.inner_text('#topSheet'), 'changes a percentage')
    pg.click('#versionBtn'); pg.fill('#f-vlabel', 'Test version'); pg.press('#f-vlabel', 'Enter'); pg.wait_for_timeout(200)
    check(pg.locator('#verList li').count() == 2, 'saves a version')
    pg.click('#compareBtn')
    pg.select_option('#cmpSel', 'budget-version-september')
    cmp = pg.inner_text('#cmpTable')
    check('3000 Editorial' in cmp and '+' in cmp and '−' in cmp, 'compares accounts with a saved version')
    pg.click('#compareDialog button[type=submit]')
    pg.click('[data-line="line-2100-9"] [data-delline]'); pg.wait_for_timeout(200)
    check(pg.locator('[data-line="line-2100-9"]').count() == 0, 'removes a line')
    with pg.expect_download() as d:
        pg.click('#csvBtn')
    rows = list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
    editor = next(r for r in rows if r[3] == 'Editor')
    check(rows[0][0] == 'Account number' and editor[4] == '32' and editor[11] == '78848.00' and rows[-1][1] == 'Total', 'CSV lists every line with its fringe, then the total')
    pg.click('#addGlobalBtn'); pg.fill('#globals .g-name', 'Edit weeks'); pg.locator('#globals .g-name').dispatch_event('change'); pg.fill('#globals .g-val', '10'); pg.locator('#globals .g-val').dispatch_event('change')
    pg.click('[data-line="line-1200-3"] [data-moreline]'); pg.select_option('#l-global', label='Edit weeks (10)'); pg.fill('#l-times', '4'); pg.click('#lineForm button[type="submit"]'); pg.wait_for_timeout(200)
    check(pg.input_value('[data-line="line-1200-3"] [data-k="quantity"]') == '40' and pg.get_attribute('[data-line="line-1200-3"] [data-k="quantity"]', 'readonly') is not None and 'Quantity: Edit weeks × 4' in pg.inner_text('[data-line="line-1200-3"]'), "a line's quantity comes from a global")
    pg.click('[data-line="line-1300-4"] [data-moreline]'); pg.select_option('#l-global', label='Edit weeks (10)'); pg.fill('#l-times', '4'); pg.click('#lineForm button[type="submit"]'); pg.wait_for_timeout(200)
    pg.fill('#globals .g-val', '11'); pg.locator('#globals .g-val').dispatch_event('change'); pg.wait_for_timeout(200)
    pg.locator('#topHead').click()
    check(pg.input_value('[data-line="line-1200-3"] [data-k="quantity"]') == '44' and pg.input_value('[data-line="line-1300-4"] [data-k="quantity"]') == '44' and '$73,920.00' in pg.inner_text('[data-line="line-1300-4"] [data-tot]'), 'changing the global changes every line that uses it')
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    check('Used by 2 lines: Producer, Director' in pg.inner_text('#globals'), 'shows which lines use each global')
    check('Top sheet' in pg.inner_text('#report') and 'Permit fees' in pg.inner_text('#report'), 'prints the top sheet and detail')
    data = saved_project(pg, fake)
    b = data['budget']
    pr = next(l for l in b['lines'] if l['id'] == 'line-1200-3')
    check(b['globals'][0]['name'] == 'Edit weeks' and b['globals'][0]['value'] == 11 and pr['quantityGlobal'] == b['globals'][0]['id'] and pr['quantityTimes'] == 4 and pr['quantity'] == 44, 'saves globals, and the quantity they give each line')
    check(len(b['versions']) == 2 and any(a['name'] == 'Impact campaign' for a in b['accounts']) and b['markups'][0]['percent'] == 5 and
          next(l for l in b['lines'] if l['id'] == 'line-3000-16')['quantity'] == 32 and not any(l['id'] == 'line-2100-9' for l in b['lines']), 'the budget is saved')
    check(data['grants'] == original['grants'] and data['financePlan'] == original['financePlan'] and data['budgetFormats'] == original['budgetFormats'], "other tools' data is unchanged")
    check(not errs, 'no page errors %s' % errs)
    ctx.close()
    ctx, pg, errs = new_page(browser, 'budget', fake)
    pg.click('#templateBtn'); pg.wait_for_timeout(200)
    check(pg.locator('.acct').count() == 19 and 'Festivals and outreach' in pg.inner_text('#sections'), 'starts from the documentary accounts')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_budget_converter(browser, fake):
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'budget-converter', fake, extra=';window.__downloads=[];')
    open_sample(pg, fake)
    check('Not mapped yet' in pg.inner_text('#conv') and '2300 Locations: Location fees' in pg.inner_text('#checks'), 'flags a line that does not map')
    pg.select_option('[data-account="account-2300"]', 'category-rb-other'); pg.wait_for_timeout(100)
    check('Not mapped yet' not in pg.inner_text('#conv') and 'left out on purpose' in pg.inner_text('#checks'), 'mapping the account clears the flag; the left-out contingency still shows')
    pg.select_option('[data-markup="markup-contingency"]', 'category-rb-other'); pg.wait_for_timeout(100)
    grand = budget_grand(original['budget'])
    check('Everything is mapped' in pg.inner_text('#checks') and pg.inner_text('#conv').count('${:,.0f}'.format(grand)) == 2, 'the converted total matches the budget once everything is mapped')
    pg.click('[data-account="account-1000"] ~ details summary')
    pg.select_option('[data-line="line-1000-0"]', 'category-rb-personnel'); pg.wait_for_timeout(100)
    check('1 sent elsewhere' in pg.inner_text('#mapping'), 'sends one line to another category')
    pg.select_option('[data-split="line-1000-0"]', 'category-rb-other'); pg.wait_for_timeout(100)
    pg.fill('[data-splitpct="line-1000-0"]', '20'); pg.dispatch_event('[data-splitpct="line-1000-0"]', 'change'); pg.wait_for_timeout(100)
    check(pg.input_value('[data-splitpct="line-1000-0"]') == '20' and 'Everything is mapped' in pg.inner_text('#checks'), 'splits one line across two categories, and the total still matches')

    pg.click('#addBtn')
    pg.select_option('#f-preset', 'sf424a')
    check(pg.locator('#catRows .cat-row').count() == 8 and pg.input_value('#f-name') == 'US federal object classes (SF-424A)', 'a common format fills in its categories')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    travel = pg.locator('[data-account="account-2200"] option:checked').inner_text()
    fringe = pg.locator('#fringeTo option:checked').inner_text()
    check(travel == 'Travel' and fringe == 'Fringe benefits' and 'not mapped' in pg.inner_text('#count'), 'it maps what it can and leaves the rest to check')
    with pg.expect_download() as d:
        pg.click('#exportFormatBtn')
    fmt_text = open(d.value.path(), encoding='utf-8').read()
    fmt = json.loads(fmt_text)
    check(fmt['format'] == 'open-filmmaker-toolkit/budget-format' and fmt['accounts'].get('2200 Travel and lodging') == 'Travel' and fmt['fringes'] == 'Fringe benefits', 'saves a format file that maps by account')
    pg.set_input_files('#formatInput', files=[{'name': 'f.budget-format.json', 'mimeType': 'application/json', 'buffer': fmt_text.encode()}]); pg.wait_for_timeout(200)
    check(pg.locator('#formatSel option').count() == 3 and pg.locator('[data-account="account-2200"] option:checked').inner_text() == 'Travel', 'opens a format file and maps the accounts it names')

    pg.select_option('#formatSel', 'budget-format-riverbend'); pg.wait_for_timeout(100)
    pg.click('#editFormatBtn')
    pg.locator('#catRows .cat-sec').nth(2).fill('Post'); pg.locator('#catRows .cat-sec').nth(3).fill('Post'); pg.click('#editorSubmit'); pg.wait_for_timeout(100)
    check('Total for Post' in pg.inner_text('#conv'), "groups line items under the form's own sections")
    with pg.expect_download() as d:
        pg.click('#csvBtn')
    rows = list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
    check(rows[0] == ['Section', 'Category', 'Item', 'Amount'] and ['', 'Equipment and travel', '3000 Editorial: Edit system rental', '4200.00'] in rows and any(r[1:3] == ['', 'Total for Post'] for r in rows), 'CSV lists each category with its lines and sections')
    check(['', 'Personnel', '1000 Development and research: Archive research (80%)', '2800.00'] in rows and ['', 'Other costs', '1000 Development and research: Archive research (20%)', '700.00'] in rows, 'CSV shows each part of a split line')
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    check('Riverbend Documentary Fund' in pg.inner_text('#report') and 'Music and archival' in pg.inner_text('#report'), 'prints the converted budget for the application')
    data = saved_project(pg, fake)
    rb = next(f for f in data['budgetFormats'] if f['id'] == 'budget-format-riverbend')
    check(len(data['budgetFormats']) == 3 and rb['accountMap']['account-2300'] == 'category-rb-other' and rb['markupMap']['markup-contingency'] == 'category-rb-other' and rb['lineMap']['line-1000-0'] == 'category-rb-personnel', 'mappings are saved')
    check(rb['lineSplits'] == {'line-1000-0': {'categoryId': 'category-rb-other', 'percent': 20}} and rb['categories'][2]['section'] == 'Post' and 'section' not in rb['categories'][0], 'splits and sections are saved')
    check(data['budget'] == original['budget'] and data['grants'] == original['grants'], "other tools' data is unchanged")
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_finance_plan(browser, fake):
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'finance-plan', fake)
    open_sample(pg, fake)
    sums = pg.inner_text('#sums')
    check('$101,700' in sums and '$65,000' in sums and '$47,000' in sums and '$34,200' in sums, 'totals confirmed, pending and prospective money, and what is not cash')
    check('${:,.0f}'.format(budget_grand(original['budget'])) in pg.inner_text('#budgetLine'), 'reads the budget total from the budget')
    pg.click('[data-filter="pending"]')
    check(pg.locator('#rows .row').count() == 2, 'filters by status')
    pg.click('[data-filter="all"]')
    check('Jun 2026' in pg.inner_text('#months') and '$132,500 so far' in pg.inner_text('#months'), 'shows when money arrives, with the running total')
    pg.click('#fromGrantsBtn')
    check(pg.locator('#grantsList input').count() == 1, 'offers grants not in the plan yet')
    pg.click('#grantsForm button[type=submit]'); pg.wait_for_timeout(200)
    check('Prairie State Arts Board' in pg.inner_text('#rows'), 'adds a grant from the grant calendar')
    pg.click('[data-edit="source-northlight"]')
    check(pg.is_disabled('#f-amount') and pg.is_visible('#linkedNote'), 'a linked grant follows the grant calendar')
    pg.click('#unlinkBtn')
    pg.select_option('#f-status', 'confirmed')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check('$126,700' in pg.inner_text('#sums'), 'unlinking lets you set the status yourself')
    pg.click('#addBtn')
    pg.fill('#f-name', 'Bridge loan'); pg.select_option('#f-kind', 'loan'); pg.fill('#f-amount', '10000'); pg.select_option('#f-status', 'pending')
    pg.click('#addPayBtn'); pg.locator('#payRows .p-date').last.fill('2027-01-15'); pg.locator('#payRows .p-amount').last.fill('10000')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check('Jan 2027' in pg.inner_text('#months') and '$50,000' in pg.inner_text('#sums'), 'adds a source with a payment date')
    with pg.expect_download() as d:
        pg.click('#csvBtn')
    rows = list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
    check(rows[0][:4] == ['Source', 'Kind', 'Status', 'Amount'] and ['Bridge loan', 'Loan', 'Pending', '10000.00'] == rows[[r[0] for r in rows].index('Bridge loan')][:4], 'CSV lists every source')
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    check('Still to raise' in pg.inner_text('#report') and 'Bridge loan' in pg.inner_text('#report'), 'prints the finance plan')
    data = saved_project(pg, fake)
    src = {s['id']: s for s in data['financePlan']['sources']}
    check(len(src) == 10 and 'grantId' not in src['source-northlight'] and src['source-northlight']['status'] == 'confirmed' and src['source-northlight']['amount'] == 25000, 'sources are saved')
    check(data['grants'] == original['grants'] and data['budget'] == original['budget'], "other tools' data is unchanged")
    check(not errs, 'no page errors %s' % errs)
    ctx.close()
    nobudget = dict(original); del nobudget['budget']
    ctx, pg, errs = new_page(browser, 'finance-plan', fake)
    pg.set_input_files('#fileInput', files=[{'name': 'n.oft.json', 'mimeType': 'application/json', 'buffer': json.dumps(nobudget).encode()}])
    pg.wait_for_function("document.getElementById('filmMeta').textContent.trim() !== ''")
    pg.fill('#budgetIn', '300000'); pg.press('#budgetIn', 'Tab'); pg.wait_for_timeout(200)
    check('$86,300' in pg.inner_text('#sums'), 'without a budget, uses a total you type in')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_funder_crm(browser, fake):
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'funder-crm', fake)
    pg.clock.set_fixed_time('2026-11-01T09:00:00')  # next steps count from today
    open_sample(pg, fake)
    names = [t.split('\n')[0] for t in pg.locator('#rows .row .nm').all_inner_texts()]
    check(names == ['Riverbend Documentary Fund', 'Northern Light Media Foundation', 'Regional public television', 'Riverside County Heritage Trust', 'Eastgate Film Initiative'],
          'organizations with the soonest next step come first, passed ones last %s' % names)
    check('Local history grant: awarded' in pg.inner_text('[data-id="funder-heritage"]') and 'Last contact Oct 2, 2026' in pg.inner_text('[data-id="funder-riverbend"]'), 'rows show linked applications and the last contact')
    pg.click('[data-filter="talking"]')
    check(pg.locator('#rows .row').count() == 3, 'filters by stage')
    pg.click('[data-filter="all"]')
    pg.fill('#search', 'whitfield')
    check(pg.locator('#rows .row').count() == 1, 'searches the people at each organization')
    pg.fill('#search', '')
    pg.click('[data-done="funder-riverbend|step-riverbend-1"]'); pg.wait_for_timeout(200)
    names = [t.split('\n')[0] for t in pg.locator('#rows .row .nm').all_inner_texts()]
    check(pg.locator('#steps input').count() == 3 and names[3] == 'Riverbend Documentary Fund', 'ticking a next step marks it done')

    pg.click('[data-edit="funder-riverbend"]')
    pg.click('#addContactBtn'); row = pg.locator('#cRows .c-row').last
    row.locator('.c-name').fill('Lee Moreno'); row.locator('.c-title').fill('Director of programs'); row.locator('.c-name').dispatch_event('change')
    pg.click('#addStepBtn'); step = pg.locator('#nRows .n-row').last
    step.locator('.n-due').fill('2026-12-01'); step.locator('.n-text').fill('Send the work sample')
    pg.fill('#logDate', '2026-10-27'); pg.select_option('#logKind', 'call')
    pg.select_option('#logWho', label='Lee Moreno')
    pg.fill('#logNote', 'Lee asked for a 10-minute work sample.')
    pg.click('#logAddBtn')
    check('Lee asked for a 10-minute work sample.' in pg.inner_text('#log') and 'With Lee Moreno' in pg.inner_text('#log'), 'logs a call with one of the people')
    pg.check('#apps input[value="grant-prairie-arts"]')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    rb = pg.inner_text('[data-id="funder-riverbend"]')
    check('Next: Send the work sample, due Dec 1, 2026' in rb and 'Last contact Oct 27, 2026' in rb and 'Media artist grant: researching' in rb, 'saves people, next steps, the log and linked applications')

    check(not pg.is_visible('#fromGrantsBtn'), 'a funder whose application is already linked is not offered from the grant calendar')

    with pg.expect_download() as d:
        pg.click('#csvBtn')
    rows = list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
    rbrow = next(r for r in rows if r[0] == 'Riverbend Documentary Fund')
    check(rows[0][0] == 'Organization' and 'Dana Whitfield, Program officer, dana@example.org' in rbrow[3] and rbrow[5] == 'Send the work sample', 'CSV lists organizations with people and the next step')
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    check('Riverbend Documentary Fund' in pg.inner_text('#report') and 'Lee Moreno' in pg.inner_text('#report'), 'prints the list')
    data = saved_project(pg, fake)
    f = next(x for x in data['funders'] if x['id'] == 'funder-riverbend')
    lee = next(c for c in f['contacts'] if c['name'] == 'Lee Moreno')
    check(len(f['interactions']) == 3 and f['interactions'][-1]['contactId'] == lee['id'] and f['nextSteps'][0]['done'] is True and f['grantIds'] == ['grant-riverbend', 'grant-prairie-arts'], 'the organization is saved')
    check(data['grants'] == original['grants'] and data['financePlan'] == original['financePlan'], "other tools' data is unchanged")
    check(not errs, 'no page errors %s' % errs)
    ctx.close()
    ctx, pg, errs = new_page(browser, 'funder-crm', fake)
    pg.clock.set_fixed_time('2026-11-01T09:00:00')  # next steps count from today
    open_sample(pg, fake)
    pg.click('#fromGrantsBtn')
    pg.click('#grantsForm button[type=submit]'); pg.wait_for_timeout(200)
    check('Prairie State Arts Board' in pg.inner_text('#rows') and 'Media artist grant: researching' in pg.inner_text('#rows'), 'adds a funder from the grant calendar, linked to its application')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_cash_flow(browser, fake):
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'cash-flow', fake)
    open_sample(pg, fake)
    sums = pg.inner_text('#sums')
    check(pg.inner_text('#count') == '24 months · 19 short' and 'First short: Mar 2026' in sums and '$132,500' in sums, 'spreads costs and income across the months and flags shortfalls')
    check(pg.locator('#flow tr.short').count() == 19 and '1 cost not scheduled' in pg.inner_text('#unsched') and '$67,200' in pg.inner_text('#unsched'), 'lists what is not scheduled, deferred or in-kind')
    pg.click('#settingsBtn'); pg.uncheck('#s-pending'); pg.click('#settingsSubmit'); pg.wait_for_timeout(200)
    check('$67,500' in pg.inner_text('#sums') and 'Counting confirmed money' in pg.inner_text('#sums'), 'pending money can be left out')
    pg.click('#settingsBtn'); pg.check('#s-pending'); pg.check('#s-prospective'); pg.fill('#s-opening', '20000'); pg.click('#settingsSubmit'); pg.wait_for_timeout(200)
    sums = pg.inner_text('#sums')
    check('$167,500' in sums and '$20,000' in sums and 'Donations through the fiscal sponsor, no payment date' in pg.inner_text('#unsched'), 'prospective money can be counted; money with no date is listed')

    pg.click('#goSched')
    check(pg.is_visible('#schedView'), 'goes to the schedule from the list of unscheduled costs')
    pg.select_option('.mode[data-kind="markups"][data-id="markup-contingency"]', 'spread'); pg.wait_for_timeout(100)
    pg.fill('input[data-kind="markups"][data-id="markup-contingency"][data-k="from"]', '2027-01-01'); pg.locator('input[data-kind="markups"][data-id="markup-contingency"][data-k="from"]').dispatch_event('change'); pg.wait_for_timeout(100)
    pg.fill('input[data-kind="markups"][data-id="markup-contingency"][data-k="to"]', '2027-12-31'); pg.locator('input[data-kind="markups"][data-id="markup-contingency"][data-k="to"]').dispatch_event('change'); pg.wait_for_timeout(100)
    check('cost not scheduled' not in pg.inner_text('#unsched'), 'schedules a percentage')
    pg.select_option('.mode[data-kind="lines"][data-id="line-1300-4"]', 'same'); pg.wait_for_timeout(100)
    check('Deferred' not in pg.inner_text('#unsched'), 'a line can go back to its account schedule')
    pg.locator('[data-acct], .map').filter(has_text='Archive research').first.locator('details').evaluate('d => d.open = true')
    pg.select_option('.mode[data-kind="lines"][data-id="line-1000-0"]', 'payments'); pg.wait_for_selector('#payDialog[open]')
    pg.select_option('#p-by', 'percent'); pg.fill('#pp-d-0', '2026-02-01'); pg.fill('#pp-v-0', '30')
    pg.click('#payAdd'); pg.fill('#pp-d-1', '2026-03-15'); pg.fill('#pp-v-1', '50'); pg.locator('#pp-v-1').dispatch_event('input')
    check('$2,800 of $3,500 placed; $700 left unscheduled' in pg.inner_text('#payNote'), 'works out payments as percentages of the cost')
    pg.click('#payForm button[type="submit"]'); pg.wait_for_timeout(200)
    check('2 payments' in pg.inner_text('#sched') and 'cost not scheduled' in pg.inner_text('#unsched'), 'saves the payments and leaves the rest unscheduled')
    pg.click('#oneAdd'); pg.select_option('#o-kind', 'in'); pg.fill('#o-label', 'Bridge loan'); pg.fill('#o-date', '2026-05-01'); pg.fill('#o-amount', '10000'); pg.click('#oneForm button[type="submit"]'); pg.wait_for_timeout(200)
    check('Bridge loan' in pg.inner_text('#oneList') and '+$10,000' in pg.inner_text('#oneList'), 'adds one-off money coming in')
    pg.click('#settingsBtn'); pg.select_option('#s-period', 'week'); pg.click('#settingsSubmit'); pg.wait_for_timeout(200)
    check('weeks' in pg.inner_text('#count'), 'shows weeks')
    pg.click('#flowViewBtn')
    check('Week of' in pg.inner_text('#flow'), 'the table shows weeks')

    with pg.expect_download() as d:
        pg.click('#csvBtn')
    rows = list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
    check(rows[0] == ['Period', 'Starts', 'Out', 'In', 'Net', 'Balance', 'Short', 'Spent', 'Spent over the plan'] and rows[1][5] == '20000.00' and len(rows) > 90, 'CSV has a row for each week with the balance')
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    check('Cash flow' in pg.inner_text('#report') and 'Week of' in pg.inner_text('#report'), 'prints the table')
    data = saved_project(pg, fake)
    cf = data['cashFlow']
    check(cf['period'] == 'week' and cf['openingBalance'] == 20000 and cf['includeProspective'] is True and 'includePending' not in cf and
          cf['markups']['markup-contingency'] == {'mode': 'spread', 'from': '2027-01-01', 'to': '2027-12-31'} and 'line-1300-4' not in cf['lines'], 'the schedule is saved')
    check(cf['lines']['line-1000-0'] == {'mode': 'payments', 'by': 'percent', 'payments': [{'date': '2026-02-01', 'percent': 30}, {'date': '2026-03-15', 'percent': 50}]} and cf['oneOffs'][0]['kind'] == 'in' and cf['oneOffs'][0]['amount'] == 10000, 'saves payments on dates and one-offs')
    check(data['budget'] == original['budget'] and data['financePlan'] == original['financePlan'], "the budget and finance plan are unchanged")
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_shooting_calendar(browser, fake):
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'shooting-calendar', fake)
    pg.clock.set_fixed_time('2026-11-01T09:00:00')  # conflicts are only listed for days still to come
    open_sample(pg, fake)
    check(pg.inner_text('#count') == '4 shoot days · 2 travel · 1 hold', 'counts shoot days, travel days and holds')
    pg.click('#thisMonth')
    now = datetime.date(2026, 11, 1)
    steps = (2026 * 12 + 4) - (now.year * 12 + now.month - 1)
    for _ in range(abs(steps)):
        pg.click('#nextMonth' if steps > 0 else '#prevMonth')
    check('May 2026' in pg.inner_text('#calTitle') and pg.locator('#calGrid .ev').count() == 4 and pg.locator('#calGrid .ev.cs').count() == 1, 'the month view shows the days, marking the one with a call sheet')
    pg.click('#listViewBtn'); pg.check('#showPast')
    check(pg.locator('#list .row').count() == 7 and pg.locator('#list .block-head').count() == 3 and 'Day 2 of 2' in pg.inner_text('[data-id="shootday-may-2"]'), 'the list groups days by trip and numbers the shoot days')

    pg.click('#addBtn')
    pg.fill('#f-date', '2027-03-17'); pg.fill('#f-through', '2027-03-19')
    pg.fill('#f-title', 'Grain elevator b-roll'); pg.fill('#f-block', 'Spring melt')
    pg.select_option('#f-location', 'location-grain-elevator'); pg.check('#people input[value="person-teo-ramirez"]')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check(pg.inner_text('#count') == '7 shoot days · 2 travel · 1 hold' and 'Day 4 of 4' in pg.inner_text('#list'), 'adds several days at once')

    pg.click('#list [data-edit="shootday-mar-1"]')
    pg.click('#addTimeBtn'); pg.locator('#sched .t-time').nth(0).fill('09:30'); pg.locator('#sched .t-what').nth(0).fill('Interview with Leon')
    pg.click('#addTimeBtn'); pg.locator('#sched .t-time').nth(1).fill('07:00'); pg.locator('#sched .t-what').nth(1).fill('Crew call')
    pg.click('#newPerson summary'); pg.fill('#nw-name', 'Noor Haddad'); pg.fill('#nw-role', 'Sound'); pg.click('#nwAdd')
    check(pg.locator('#people label:has-text("Noor Haddad") input').is_checked(), 'adds a new person from here, ticked for the day')
    pg.click('#callSheetBtn'); pg.wait_for_timeout(200)
    check(pg.is_visible('#csNote') and 'Call sheet started, Day 1 of 4' in pg.inner_text('#csNote') and not pg.is_visible('#callSheetBtn'), 'starts a call sheet from a shoot day')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check('7:00 AM to 9:30 AM' in pg.inner_text('[data-id="shootday-mar-1"]'), "shows the day's times in the list")
    pg.click('#list [data-edit="shootday-may-travel-back"]'); pg.click('#deleteBtn'); pg.wait_for_timeout(200)

    pg.click('#addBtn'); pg.fill('#f-date', '2027-03-17'); pg.fill('#f-title', 'Second unit at the levee')
    pg.check('#people input[value="person-teo-ramirez"]')
    check('Teo Ramirez is also needed for Grain elevator b-roll' in pg.inner_text('#clash'), 'warns when someone is needed in two places on the same day')
    pg.click('#newPlace summary'); pg.fill('#np-name', 'Feed store'); pg.click('#npAdd')
    check(pg.locator('#f-location option:checked').inner_text() == 'Feed store', 'adds a new location from here')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check(pg.is_visible('#clashCard') and 'Teo Ramirez' in pg.inner_text('#clashList') and 'also needed' in pg.inner_text('#list'), 'lists conflicts beside the calendar')
    pg.click('#list [data-edit]:has-text("Second unit")'); pg.click('#deleteBtn'); pg.wait_for_timeout(200)
    pg.click('#addBtn'); pg.fill('#f-date', '2027-04-02'); pg.click('#newPlace summary'); pg.fill('#np-name', 'Never saved'); pg.click('#npAdd'); pg.click('#editorCancel')

    with pg.expect_download() as d:
        pg.click('#icsBtn')
    raw = open(d.value.path(), 'rb').read()
    lines = raw.decode('utf-8').split('\r\n')
    check(raw.count(b'BEGIN:VEVENT') == 9 and raw.count(b'STATUS:TENTATIVE') == 1 and b'LOCATION:Riverside levee' in raw and all(len(l.encode()) <= 75 for l in lines), 'calendar file has every day, holds tentative')
    with pg.expect_download() as d:
        pg.click('#csvBtn')
    rows = list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
    check(rows[0][:3] == ['Date', 'Kind', 'Trip or block'] and len(rows) == 10, 'CSV lists every day')
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    check('May 2026' in pg.inner_text('#report') and 'March 2027' in pg.inner_text('#report') and pg.locator('#report .r-month').count() == 3, 'prints a page for each month with days')
    data = saved_project(pg, fake)
    sheet = data['callSheets'][-1]
    day = next(x for x in data['shootDays'] if x['id'] == 'shootday-mar-1')
    check(len(data['shootDays']) == 9 and day['callSheetId'] == sheet['id'] and sheet['date'] == '2027-03-16' and sheet['dayLabel'] == 'Day 1 of 4' and sheet['locationId'] == 'location-grain-elevator'
          and {'personId': 'person-leon-pryor', 'role': 'Interview subject'} in sheet['crew'], 'the days and the new call sheet are saved')
    check(sheet['schedule'] == [{'time': '07:00', 'description': 'Crew call'}, {'time': '09:30', 'description': 'Interview with Leon'}] and day['schedule'][0] == {'time': '07:00', 'what': 'Crew call'}, "the day's times are saved and start the call sheet's schedule")
    noor = next(p for p in data['people'] if p['name'] == 'Noor Haddad')
    check(noor['roles'] == ['Sound'] and noor['id'] in day['personIds'] and [l['name'] for l in data['locations'] if l['id'] not in [x['id'] for x in original['locations']]] == ['Feed store'], 'new people and places join the project only when a saved day uses them')
    check(data['callSheets'][0] == original['callSheets'][0] and data['people'][:len(original['people'])] == original['people'] and data['locations'][:len(original['locations'])] == original['locations'], "other tools' data is unchanged")
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_interview_prep(browser, fake):
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'interview-prep', fake)
    open_sample(pg, fake)
    check(pg.locator('#rows .row').count() == 2 and '1 of 2 beats with no questions' in pg.inner_text('[data-id="interview-leon"]'), 'lists planned interviews and flags a beat with no questions')
    pg.click('[data-filter="done"]')
    check(pg.locator('#rows .row').count() == 1, 'filters done interviews')
    pg.click('[data-filter="planned"]')

    pg.click('[data-edit="interview-leon"]')
    check(pg.is_visible('#fromSubject'), 'offers notes from the subject tracker')
    pg.click('#fromSubjectBtn')
    pg.fill('#newQ', 'Who did the town blame?'); pg.press('#newQ', 'Enter')
    last = pg.locator('#qs .q').last
    last.locator('[data-beat]').select_option('beat-leon-blame')
    pg.locator('#qs .q').last.locator('[data-must]').check()
    pg.locator('#qs .q').last.locator('[data-move="-1"]').click()
    order = [pg.locator('#qs .q textarea').nth(i).input_value() for i in range(4)]
    check(order[2] == 'Who did the town blame?' and pg.locator('#qs .q').nth(2).get_attribute('class') == 'q must', 'adds a question, marks it must-ask and moves it up')
    check('1 question' in pg.locator('#beats .beat-row').nth(1).inner_text(), 'the beat now has a question')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    leon = pg.inner_text('[data-id="interview-leon"]')
    check('4 questions, 2 must-ask' in leon and '2 beats covered' in leon, 'saves the questions and beats')

    pg.click('[data-edit="interview-leon"]')
    pg.locator('#qs .q').nth(3).locator('[data-follow]').check(); pg.wait_for_timeout(100)
    check(pg.locator('#qs .q .num').nth(3).inner_text() == '3a' and 'follow' in pg.locator('#qs .q').nth(3).get_attribute('class'), 'tucks a follow-up under the question before it')
    pg.locator('#qs .q').nth(0).locator('[data-tobank]').click(); pg.wait_for_timeout(100)
    first_q = pg.locator('#qs .q textarea').nth(0).input_value()
    check(first_q in pg.inner_text('#bankList') and pg.locator('#qs .q').nth(0).locator('[data-tobank]').is_disabled(), 'saves a question to the question bank')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    pg.click('#addBtn')
    pg.fill('#f-name', 'Doris Kemp'); pg.fill('#f-date', '2027-01-05')
    pg.fill('#newQ', 'What do the county records show?'); pg.click('#addQBtn')
    check(pg.is_visible('#fromBank'), 'offers the question bank in another interview')
    pg.click('#bankAddBtn')
    check(pg.locator('#qs .q textarea').nth(1).input_value() == first_q and not pg.is_visible('#fromBank'), 'adds a question from the bank')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check('In 2 interviews' in pg.inner_text('#bankList'), 'the bank shows how many interviews use each question')
    check('Doris Kemp' in pg.inner_text('#rows') and 'Not in the project yet' in pg.inner_text('#rows'), 'adds an interview with someone not in the project')

    pg.select_option('#printSel', 'interview-ruth')
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    r = pg.inner_text('#report')
    check('Interview: Ruth Hammond' in r and 'Hammond house' in r and 'Nov 10, 2026' in r and r.count('★') >= 4 and 'The night the levee broke' in r, 'prints a one-page guide for the interview picked')
    with pg.expect_download() as d:
        pg.click('#csvBtn')
    rows = list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
    check(rows[0] == ['Interviewee', 'Date', 'Order', 'Question', 'Must ask', 'Story beat', 'Asked'] and len(rows) == 17 and any(r[0] == 'Leon Pryor' and r[2] == '3a' for r in rows), 'CSV lists every question in order, with follow-ups numbered under their question')
    data = saved_project(pg, fake)
    lv = next(i for i in data['interviews'] if i['id'] == 'interview-leon')
    check(lv['questions'][3].get('followUp') is True and data['questionBank'] == [{'id': data['questionBank'][0]['id'], 'text': first_q}], 'saves follow-ups and the question bank')
    subj = next(s for s in original['subjects'] if s['id'] == 'subject-leon')
    check([q['text'] for q in lv['questions']][2] == 'Who did the town blame?' and lv['questions'][2]['must'] is True and lv['questions'][2]['beatId'] == 'beat-leon-blame'
          and subj['about'] in lv['research'], 'the interview is saved in order, with the subject notes')
    check(any(i.get('name') == 'Doris Kemp' and 'personId' not in i for i in data['interviews']), 'someone not in the project is saved by name')
    check(data['people'] == original['people'] and data['subjects'] == original['subjects'] and data['shootDays'] == original['shootDays'], "other tools' data is unchanged")
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_field_journal(browser, fake):
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'field-journal', fake)
    open_sample(pg, fake)
    check(pg.locator('#rows .row').count() == 3 and pg.locator('#rows .row').first.get_attribute('data-id') == 'journal-flood-markers', 'lists entries, newest first')
    check('Shoot day: May 12, 2026: Day 1 of 2' in pg.inner_text('[data-id="journal-levee-dawn"]') and 'Riverside levee' in pg.inner_text('[data-id="journal-levee-dawn"]'), 'shows the shoot day and tags')
    pg.fill('#search', 'wind noise')
    check(pg.locator('#rows .row').count() == 1 and pg.is_visible('[data-id="journal-quiet-room"]'), 'search finds words in the text')
    pg.fill('#search', 'grain elevator')
    check(pg.locator('#rows .row').count() == 1 and pg.is_visible('[data-id="journal-flood-markers"]'), 'search finds a tagged location')
    pg.fill('#search', 'day 1 of 2')
    check(pg.locator('#rows .row').count() == 1 and pg.is_visible('[data-id="journal-levee-dawn"]'), 'search finds the linked shoot day')
    pg.fill('#search', '')
    pg.select_option('#fPerson', 'person-daniel-okafor')
    check(pg.locator('#rows .row').count() == 2, 'filters by person')
    pg.select_option('#fKind', 'learned')
    check(pg.locator('#rows .row').count() == 1, 'filters by kind as well')
    pg.select_option('#fPerson', ''); pg.select_option('#fKind', '')

    pg.click('#addBtn')
    check(pg.input_value('#f-date') != '', 'a new entry starts with today')
    pg.fill('#f-date', ''); pg.fill('#f-title', 'Second unit at the elevator'); pg.fill('#f-text', 'Fictional test entry: dust everywhere.\nBring masks.')
    pg.select_option('#f-kind', 'learned')
    pg.select_option('#f-sheet', 'callsheet-day-1')
    check(pg.input_value('#f-date') == '2026-05-12', 'picking a call sheet fills the empty date')
    pg.check('[data-person="person-lena-ward"]'); pg.check('[data-location="location-grain-elevator"]')
    pg.fill('#f-tags', 'dust, safety, dust')
    pg.evaluate("const t = document.getElementById('f-text'); t.focus(); t.setSelectionRange(t.value.indexOf('Bring'), t.value.length)"); pg.click('[data-fmt="list"]')
    pg.evaluate("const t = document.getElementById('f-text'); const i = t.value.indexOf('dust everywhere'); t.focus(); t.setSelectionRange(i, i + 4)"); pg.click('[data-fmt="bold"]')
    check(pg.input_value('#f-text') == 'Fictional test entry: **dust** everywhere.\n- Bring masks.', 'the toolbar adds bold and list formatting')
    pg.set_input_files('#photoInput', files=[{'name': 'dust.png', 'mimeType': 'image/png', 'buffer': TINY_PNG}])
    pg.wait_for_function("document.querySelectorAll('#atts .att').length === 1")
    pg.set_input_files('#audioInput', files=[{'name': 'note.mp3', 'mimeType': 'audio/mpeg', 'buffer': b'ID3\x03\x00\x00\x00\x00\x00\x00fake audio'}])
    pg.wait_for_function("document.querySelectorAll('#atts .att').length === 2")
    check(pg.locator('#atts audio').count() == 1, 'attaches a photo and an audio note')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check(pg.locator('#rows .row').count() == 4 and 'Lena Ward' in pg.inner_text('#rows'), 'adds an entry tagged with a person and a location')
    new_row = pg.inner_text('#rows .row:has-text("Second unit at the elevator")')
    check('#dust' in new_row and '#safety' in new_row and '1 photo, 1 audio note' in new_row and '**' not in new_row, 'shows your own tags, attachments and plain text in the list')
    pg.select_option('#fTag', 'safety')
    check(pg.locator('#rows .row').count() == 1, 'filters by your own tag')
    pg.select_option('#fTag', '')
    pg.click('[data-edit="journal-quiet-room"]')
    pg.uncheck('[data-person="person-daniel-okafor"]')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)

    with pg.expect_download() as d:
        pg.click('#mdBtn')
    md = open(d.value.path(), encoding='utf-8').read()
    check(d.value.suggested_filename.endswith('-field-journal.md') and md.startswith('# Field journal: The River Keeps') and '## 2026-05-12 · The levee at dawn' in md
          and 'People: Ana Reyes, Daniel Okafor' in md and 'Locations: Riverside levee' in md and '*Shoot day: May 12, 2026: Day 1 of 2*' in md and md.index('The levee at dawn') < md.index('Open on the flood markers'), 'Markdown export lists every entry, oldest first, with tags and the shoot day')
    pg.fill('#search', 'masks')
    with pg.expect_download() as d:
        pg.click('#mdBtn')
    md = open(d.value.path(), encoding='utf-8').read()
    check('Second unit at the elevator' in md and 'The levee at dawn' not in md and '**dust** everywhere' in md and '*Photo: dust.png*' in md, 'Markdown exports only the entries found by a search, with formatting and attachments')
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    check('Second unit at the elevator' in pg.inner_text('#report') and 'The levee at dawn' not in pg.evaluate('document.getElementById("report").textContent'), 'prints the entries shown')
    check(pg.locator('#report .r-text strong').inner_text() == 'dust' and pg.locator('#report .r-text li').inner_text() == 'Bring masks.' and pg.locator('#report .r-photos img').count() == 1 and 'Audio note: note.mp3' in pg.inner_text('#report'), 'prints the formatting, the photo and the audio note')
    pg.fill('#search', '')

    data = saved_project(pg, fake)
    new = next(e for e in data['journal'] if e.get('title') == 'Second unit at the elevator')
    check(new['date'] == '2026-05-12' and new['kind'] == 'learned' and new['callSheetId'] == 'callsheet-day-1' and new['personIds'] == ['person-lena-ward']
          and new['locationIds'] == ['location-grain-elevator'] and new['text'].endswith('Bring masks.'), 'the new entry is saved with its tags and shoot day')
    atts = [a for a in data['assets'] if a['id'] in new['assetIds']]
    check(new['tags'] == ['dust', 'safety'] and sorted(a['type'] for a in atts) == ['journal audio', 'journal photo'] and all(a['data'].startswith('data:') for a in atts), 'saves your tags, and the photo and audio note in the project file')
    quiet = next(e for e in data['journal'] if e['id'] == 'journal-quiet-room')
    check('personIds' not in quiet and quiet['locationIds'] == ['location-hammond-house'], 'removing every tag drops the empty list')
    check(data['journal'][0] == original['journal'][0] and data['people'] == original['people'] and data['locations'] == original['locations'] and data['callSheets'] == original['callSheets']
          and data['interviews'] == original['interviews'], "other tools' data is unchanged")
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_versions(browser, fake):
    # Earlier versions: each save keeps a copy in the browser, with what restoring it would undo.
    ctx, pg, errs = new_page(browser, 'deal-memos', fake)
    open_sample(pg, fake)
    def retitle(t):
        pg.click('#editProjectBtn'); pg.fill('#p-title', t); pg.click('#projectForm button[type=submit]'); pg.wait_for_timeout(100)
        saved_project(pg, fake); pg.wait_for_timeout(200)
    retitle('Version A')
    retitle('Version B')
    pg.click('#oftVersionsBtn'); pg.wait_for_selector('#oftVersionsDialog[open]')
    items = pg.locator('#oftVersionsList li')
    check(items.count() == 3 and items.nth(0).locator('[data-restore]').count() == 0 and 'changed title in Project details' in items.nth(1).inner_text() and items.nth(2).locator('[data-restore]').count() == 1,
          'keeps the file before the first save and each save after, with what restoring undoes (%s)' % [items.nth(i).inner_text() for i in range(items.count())])
    items.nth(2).locator('[data-restore]').click(); pg.wait_for_timeout(200)
    check(pg.inner_text('#filmTitle') == 'The River Keeps' and 'Unsaved' in pg.inner_text('#fileState') and pg.is_hidden('#oftVersionsDialog'), 'restores a version, unsaved until you save')
    data = saved_project(pg, fake)
    check(data['project']['title'] == 'The River Keeps' and len([c for c in data['contracts'] if c.get('type') == 'deal memo']) == 3, 'saving keeps the restored version')
    pg.reload(); pg.wait_for_timeout(300)
    open_sample(pg, fake)
    pg.click('#oftVersionsBtn'); pg.wait_for_selector('#oftVersionsDialog[open]')
    check(pg.locator('#oftVersionsList li').count() >= 3, 'the copies are still there after the page is closed')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()


def test_project_setup(browser, fake):
    # Start a new project in four steps: basics, people, places and dates. Only the title is required.
    ctx = browser.new_context(accept_downloads=True, viewport={'width': 1280, 'height': 900})
    ctx.add_init_script(NO_PICKERS)
    pg = ctx.new_page(); errs = []
    pg.on('pageerror', lambda e: errs.append(str(e)))
    pg.goto('file://%s/index.html' % root)
    pg.click('#newProject')
    steps = pg.locator('#setupSteps li').all_inner_texts()
    check(steps == ['Basics', 'People', 'Places', 'Dates'] and pg.get_attribute('#setupSteps li[data-step="0"]', 'aria-current') == 'step' and not pg.is_visible('#newSkip'), 'setup has four steps, and the first one can\'t be skipped')
    pg.click('#newNext')
    check("film's title" in pg.inner_text('#newErr') and pg.is_visible('.step[data-step="0"]'), 'the title is required')
    pg.fill('#newFilmTitle', 'Fact Checkers'); pg.check('input[name="newKind"][value="documentary"]')
    pg.fill('#newLogline', 'The people who check what we read.'); pg.select_option('#newStage', 'production')
    pg.click('#newNext')
    check(pg.is_visible('.step[data-step="1"]') and pg.evaluate("document.activeElement.id") == 'newPeople', 'then people, with the paste box ready')
    pg.fill('#newPeople', 'Maria Chen, subject\nSam Ito, cinematographer\nPriya Raman, research chief\nSam Ito')
    check("You'll add 3 people" in pg.inner_text('#newPeopleCount'), 'it counts the people, without repeats')
    pg.click('#newBack')
    check(pg.input_value('#newFilmTitle') == 'Fact Checkers', 'Back keeps what you typed')
    pg.click('#newNext'); pg.click('#newNext')
    pg.fill('#newPlaces', 'Newsroom, 5 Main St\nCourthouse')
    pg.click('#newNext')
    rows = pg.locator('#newDates .setup-date')
    rows.nth(0).locator('input[type=date]').fill('2027-02-01'); rows.nth(0).locator('input[type=text]').fill('Newsroom day 1')
    rows.nth(1).locator('input[type=date]').fill('2027-01-15'); rows.nth(1).locator('input[type=text]').fill('State arts grant'); rows.nth(1).locator('select').select_option('grant')
    pg.click('#newDateAdd')
    rows.nth(2).locator('input[type=date]').fill('2027-03-01'); rows.nth(2).locator('input[type=text]').fill('True/False'); rows.nth(2).locator('select').select_option('festival')
    with pg.expect_download() as d:
        pg.click('#newNext')
    made = json.loads(open(d.value.path(), encoding='utf-8').read())
    pr = made['project']
    check(pr['title'] == 'Fact Checkers' and pr['kind'] == 'documentary' and pr['stage'] == 'production' and pr['logline'] == 'The people who check what we read.', 'the basics are in the file')
    maria = next(x for x in made['people'] if x['name'] == 'Maria Chen')
    check(len(made['people']) == 3 and maria.get('onCamera') and any(x.get('personId') == maria['id'] for x in made['subjects']) and next(x for x in made['people'] if x['name'] == 'Sam Ito')['roles'] == ['cinematographer'],
          'people are in the file, and subjects are in the subject tracker')
    check([l['name'] for l in made['locations']] == ['Newsroom', 'Courthouse'] and made['locations'][0]['address'] == '5 Main St', 'places are in the file')
    check(made['shootDays'][0]['date'] == '2027-02-01' and made['grants'][0]['deadline'] == '2027-01-15' and made['festivals'][0]['name'] == 'True/False' and made['festivals'][0]['status'] == 'planned',
          'dates go to the shooting calendar, grant calendar and festival submissions')
    pg.wait_for_selector('#dashTitle')
    check('Fact Checkers' in pg.inner_text('#dashTitle') and 'The people who check what we read.' in pg.inner_text('#partBody'), 'the project opens on Overview, with its logline')
    check("Next for a film that's shooting" in pg.inner_text('#partBody') and pg.locator('.next-up a[href="tools/call-sheet/index.html"]').count() == 1, 'Overview suggests what comes next for where you are')
    pg.click('.parts [data-part="people"]')
    check(pg.locator('#partBody .part-acts a[href="tools/people/index.html#paste"]').count() == 1 and pg.locator('#partBody .part-glance div').count() == 4, 'People has Paste a list and a summary')
    check('3' in pg.inner_text('#partBody .part-glance div:first-child'), 'the summary counts everyone')
    pg.click('.parts [data-part="money"]')
    check('Not started' in pg.inner_text('#partBody .part-glance') and '1' in pg.inner_text('#partBody .part-glance div:nth-child(3)'), 'Money sums up the budget and grants')
    pg.click('.parts [data-part="places"]')
    pg.click('#partBody .part-acts a[href="tools/location-scout/index.html#paste"]')
    pg.wait_for_selector('#oftPaste[open]')
    check('Newsroom' in pg.inner_text('#places'), 'Paste a list opens in Locations, with the project')
    pg.keyboard.press('Escape')
    # Where you are can be changed in any tool's Film details.
    pg.click('#editProjectBtn')
    check(pg.input_value('#p-oftStage') == 'production' and pg.input_value('#p-oftLogline') == 'The people who check what we read.', 'Film details shows where you are and the logline')
    pg.select_option('#p-oftStage', 'post')
    pg.click('#projectForm button[type=submit]')
    pg.click('.home-link'); pg.wait_for_selector('#dashTitle')
    pg.click('.parts [data-part="overview"]')
    check("Next for a film that's editing" in pg.inner_text('#partBody'), 'changing it there changes what Overview suggests')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()


def test_new_project(browser, fake):
    # The Start here box: open a project, get the sample, or start a new project, which saves a file and opens it.
    for picker in (True, False):
        ctx = browser.new_context(accept_downloads=True, viewport={'width': 375, 'height': 800})
        ctx.add_init_script(FAKE_PICKERS if picker else NO_PICKERS)
        pg = ctx.new_page(); errs = []
        pg.on('pageerror', lambda e: errs.append(str(e)))
        pg.goto('file://%s/index.html' % root)
        if picker:
            check(pg.locator('#firstRun, #firstRunShow').count() == 0 and 'two questions' not in pg.inner_text('body'), 'the home page has no first-run questions')
            box = pg.evaluate("[...document.querySelectorAll('.start .open-box .btn')].filter(b => b.offsetParent).map(b => [b.textContent, Math.round(b.getBoundingClientRect().top)])")
            check([b[0] for b in box] == ['Open your project file', 'Get the sample project', 'Start a new project'] and box[2][1] > box[0][1], 'Start a new project sits under the open and sample buttons')
        pg.click('#newProject')
        check(pg.is_visible('#newDialog') and pg.evaluate("document.activeElement.id") == 'newFilmTitle', 'it asks for the title')
        pg.fill('#newFilmTitle', 'Night Harbor')
        for _ in range(3):
            pg.click('#newNext')
        check(pg.inner_text('#newNext') == 'Make the project file', 'the last setup step makes the file')
        if picker:
            pg.click('#newNext'); pg.wait_for_selector('#dashTitle')
            made = json.loads(pg.evaluate('window.__file.text'))
            check(pg.evaluate('window.__writes') == 1 and made['project']['title'] == 'Night Harbor' and made['formatVersion'] == 1, 'it saves the new project where you choose')
        else:
            with pg.expect_download() as d:
                pg.click('#newNext')
            made = json.loads(open(d.value.path(), encoding='utf-8').read())
            check(d.value.suggested_filename == 'night-harbor.oft.json' and made['project']['title'] == 'Night Harbor', 'without the file picker, it downloads the new project')
            pg.wait_for_selector('#dashTitle')
        check('Night Harbor' in pg.inner_text('#dashTitle') and not pg.is_visible('#newDialog'), 'and opens it on the home page')
        check(pg.evaluate('document.documentElement.scrollWidth') <= 375, 'fits at phone width')
        pg.goto('file://%s/tools/budget/index.html' % root)
        pg.wait_for_function("document.getElementById('filmTitle').textContent.includes('Night Harbor')")
        check(True, 'the tools open the new project too')
        check(not errs, 'no page errors %s' % errs)
        ctx.close()



def test_offline(browser, fake):
    # Installed from the web: the service worker keeps every page, and the toolkit opens with no connection.
    import functools, http.server, socketserver, threading
    manifest = json.loads((root / 'manifest.webmanifest').read_text())
    check(manifest['display'] == 'standalone' and all((root / i['src']).is_file() for i in manifest['icons']), 'the web app manifest names icons that exist')
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass
    handler = functools.partial(Quiet, directory=str(root))
    srv = socketserver.ThreadingTCPServer(('127.0.0.1', 0), handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = 'http://127.0.0.1:%d/' % srv.server_address[1]
    tools = sorted(p.parent.name for p in (root / 'tools').glob('*/index.html'))
    ctx = browser.new_context()
    pg = ctx.new_page()
    errs = []
    pg.on('pageerror', lambda e: errs.append('%s: %s' % (pg.url, e)))
    try:
        pg.goto(base + 'index.html')
        pg.wait_for_function("document.getElementById('offlineState').textContent.length > 0", timeout=30000)
        n = pg.evaluate("caches.open('oft-pages-v1').then(c => c.keys()).then(k => k.map(r => new URL(r.url).pathname))")
        check(all(any(x.endswith('/tools/%s/index.html' % t) for x in n) for t in tools) and 'opens offline' in pg.inner_text('#offlineState'), 'every tool is kept for offline use (%d pages)' % len(n))
        # Stop the server, so nothing can come from the network.
        srv.shutdown(); srv.server_close()
        for t in ['budget', 'call-sheet', tools[-1]]:
            pg.goto(base + 'tools/%s/index.html' % t)
            check(pg.locator('.home-link').count() == 1 and pg.evaluate('!!navigator.serviceWorker.controller'), '%s opens offline' % t)
        pg.goto(base + 'index.html')
        check(pg.locator('#offlineNote').count() == 1, 'the home page opens offline')
    finally:
        ctx.close()
        srv.shutdown()
    check(not errs, 'no page errors %s' % errs)


def test_compare_versions(browser, fake):
    # Versions to compare: several treatments, saved boards and plans, report periods, answer versions, and deliveries.
    def change(pg, sel, text):
        pg.fill(sel, text); pg.locator(sel).dispatch_event('input'); pg.locator(sel).dispatch_event('change'); pg.wait_for_timeout(100)
    ctx, pg, errs = new_page(browser, 'treatment-builder', fake)
    open_sample(pg, fake)
    main_logline = pg.input_value('#t-logline')
    pg.click('#trNewBtn'); pg.fill('#trName', 'Short version'); pg.click('#trSave'); pg.wait_for_timeout(150)
    check(pg.locator('#trSel option').count() == 2 and pg.input_value('#t-logline') == main_logline, 'another treatment starts as a copy')
    change(pg, '#t-logline', 'A short logline.')
    pg.focus('#trSel'); pg.select_option('#trSel', ''); pg.wait_for_timeout(100)
    check(pg.input_value('#t-logline') == main_logline, 'the main treatment keeps its own text')
    data = saved_project(pg, fake)
    o = data['treatment']['others'][0]
    check(o['name'] == 'Short version' and o['sections']['logline'] == 'A short logline.' and data['treatment']['sections']['logline'] == main_logline, 'saves each treatment')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

    ctx, pg, errs = new_page(browser, 'structure-board', fake)
    open_sample(pg, fake)
    n = pg.locator('#board .card, #board [data-card]').count()
    pg.fill('#verBox input', 'Before the screening'); pg.click('#verBox [data-v-save]'); pg.wait_for_timeout(100)
    pg.click('#addBtn'); pg.fill('#f-title', 'Archive montage'); pg.click('#editorSubmit'); pg.wait_for_timeout(150)
    pg.click('#verBox [data-v-cmp="0"]')
    check(pg.is_visible('#oftCmpDialog') and 'Archive montage' in ' '.join(pg.locator('#oftCmpDialog ins').all_inner_texts()) and 'part' in pg.inner_text('#oftCmpSum'), 'compares a saved board with now, marking what was added')
    pg.click('#oftCmpClose')
    pg.click('#verBox [data-v-restore="0"]'); pg.wait_for_timeout(150)
    data = saved_project(pg, fake)
    check(not any(c.get('title') == 'Archive montage' for c in data['structure']['cards']) and data['structure']['versions'][0]['label'] == 'Before the screening', 'restores a saved board')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

    ctx, pg, errs = new_page(browser, 'theory-of-change', fake)
    open_sample(pg, fake)
    pg.click('#verBox [data-v-save]'); pg.wait_for_timeout(100)
    change(pg, '#goal', 'Residents shape the levee plan.')
    pg.click('#verBox [data-v-cmp="0"]')
    rows = pg.locator('#oftCmpRows .oft-cmp-row:not(.same) h3').all_inner_texts()
    check(len(rows) == 1 and rows[0].startswith('Goal') and '1 of 5 parts differs' in pg.inner_text('#oftCmpSum'), 'compares the plan as it changes (%s)' % rows)
    pg.click('#oftCmpClose')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

    ctx, pg, errs = new_page(browser, 'impact-report', fake)
    open_sample(pg, fake)
    pg.click('#verBox [data-v-save]'); pg.wait_for_timeout(100)
    check('Sep 1, 2026 to Mar 31, 2027' in pg.inner_text('#verBox'), 'saves the period under its dates')
    pg.fill('#from', '2027-04-01'); pg.locator('#from').dispatch_event('change'); pg.fill('#to', '2027-09-30'); pg.locator('#to').dispatch_event('change')
    change(pg, '#summary', 'The second season of screenings.')
    pg.click('#verBox [data-v-cmp="0"]')
    differ = pg.locator('#oftCmpRows .oft-cmp-row:not(.same) h3').all_inner_texts()
    check(any(x.startswith('Period') for x in differ) and any(x.startswith('Summary') for x in differ), 'puts two periods side by side (%s)' % differ)
    pg.click('#oftCmpClose')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

    ctx, pg, errs = new_page(browser, 'narrative-library', fake)
    open_sample(pg, fake)
    pg.click('[data-edit="narrative-logline"]')
    pg.click('#cmpVersionsBtn')
    check(pg.is_visible('#oftCmpDialog') and pg.locator('#oftCmpRows .oft-cmp-row').count() == 2 and pg.locator('#oftCmpRows del, #oftCmpRows ins').count() > 0, 'compares two versions of an answer, marking the words that differ')
    pg.click('#oftCmpClose')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

    ctx, pg, errs = new_page(browser, 'deliverables', fake)
    open_sample(pg, fake)
    pg.click('#delAddBtn'); pg.wait_for_timeout(100)
    pg.fill('#deliverTo', 'Riverside Public Television'); pg.press('#deliverTo', 'Tab'); pg.wait_for_timeout(100)
    pg.click('[data-edit="dcp"]'); pg.select_option('#f-status', 'delivered'); pg.click('#editorSubmit'); pg.wait_for_timeout(100)
    check(pg.is_visible('#delPickBox') and pg.locator('#delPick option').count() == 2, 'a second delivery can be picked')
    pg.select_option('#delPick', ''); pg.wait_for_timeout(100)
    pg.click('[data-edit="dcp"]')
    first = pg.input_value('#f-status')
    pg.click('#editorCancel') if pg.locator('#editorCancel').count() else pg.keyboard.press('Escape')
    data = saved_project(pg, fake)
    o = data['deliverables']['others'][0]
    check(o['deliverTo'] == 'Riverside Public Television' and any(i.get('key') == 'dcp' and i.get('status') == 'delivered' for i in o['items']) and first != 'delivered', 'each delivery keeps its own checklist')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()


def test_translations(browser, fake):
    # Spanish and French: the home page, a tool as it draws itself, the language menu, and a screening kit in Spanish.
    ctx = browser.new_context()
    pg = ctx.new_page()
    errs = []
    pg.on('pageerror', lambda e: errs.append(str(e)))
    pg.add_init_script("if (!sessionStorage.getItem('set')) { localStorage.setItem('oft-lang', 'es'); sessionStorage.setItem('set', '1'); }")
    pg.goto('file://%s/index.html' % root); pg.wait_for_timeout(300)
    check(pg.inner_text('h1') == 'Herramientas gratuitas para cineastas documentales e independientes' and pg.evaluate('document.documentElement.lang') == 'es'
          and pg.locator('a[href="tools/budget/index.html"]').first.inner_text() == 'Presupuesto' and pg.inner_text('#prep-h') != 'Prep and shoot', 'the home page reads in Spanish')
    card = pg.locator('a[href="tools/budget-converter/index.html"]').first.locator('xpath=ancestor::li[1]').inner_text()
    check('Convierte tu presupuesto' in card, "a card line with an apostrophe is translated too (%s)" % card.replace('\n', ' / '))
    check(pg.locator('#oftLang option').count() == 3, 'every page offers the languages there are')
    check(pg.locator('header.bar #oftLang').count() == 1, 'the home page has the language menu in the top bar')
    check(pg.locator('meta[property="og:image"]').get_attribute('content').endswith('/docs/assets/share.png'), 'the page has a link preview image')
    link = pg.locator('a[href*="sharing-a-project"]').first
    check(link.inner_text() == 'cómo trabajar en un archivo compartido' and 'sharing-a-project' in link.get_attribute('href'), 'links keep their address in a translated sentence')
    pg.goto('file://%s/tools/release-tracker/index.html' % root); pg.wait_for_timeout(300)
    open_sample(pg, False)
    check(pg.inner_text('#saveBtn') == 'Guardar archivo' and 'Seguimiento de autorizaciones' in pg.inner_text('.tool-name') and 'Añadir tu nombre' in pg.inner_text('.oft-links'), 'a tool is translated, including the parts it draws as it opens')
    pg.select_option('#oftLang', 'fr'); pg.wait_for_load_state(); pg.wait_for_timeout(300)
    check(pg.inner_text('#saveBtn') == 'Enregistrer le fichier', 'picking French switches the page to French')
    pg.select_option('#oftLang', 'en'); pg.wait_for_load_state(); pg.wait_for_timeout(300)
    check(pg.inner_text('#saveBtn') == 'Save file' and pg.evaluate("localStorage.getItem('oft-lang')") == 'en', 'picking English brings the English back')
    ctx.close()
    ctx, pg, errs2 = new_page(browser, 'screening-kit', fake)
    open_sample(pg, fake)
    pg.select_option('#kitLang', 'es'); pg.wait_for_timeout(150)
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    r = pg.inner_text('#report')
    check('Kit de proyección para quienes organizan' in r and 'Cuatro semanas antes' in r and 'Confirma con nosotros la fecha' in r, 'a screening kit prints in Spanish (%s)' % r[:200])
    data = saved_project(pg, fake)
    check(data['screeningKit']['language'] == 'es', 'the kit keeps its language')
    check(not errs and not errs2, 'no page errors %s %s' % (errs, errs2))
    ctx.close()


def test_hub(browser, fake):
    for scheme, vp in [('light', {'width': 1280, 'height': 900}), ('dark', PHONE)]:
        ctx = browser.new_context(viewport=vp, color_scheme=scheme)
        pg = ctx.new_page(); errs = []
        pg.on('pageerror', lambda e: errs.append(str(e)))
        pg.goto('file://%s/index.html' % root)
        check(pg.locator('.tool').count() == len(TOOLS) and horizontal_overflow(pg) <= 1, 'home (%s): lists every tool and does not scroll sideways' % scheme)
        for k, (fg, bg) in pg.evaluate(COLORS_JS).items():
            check(contrast(fg, bg) >= 4.5, 'home (%s): %s text contrast %.1f:1' % (scheme, k, contrast(fg, bg)))
        check(not errs, 'no page errors %s' % errs)
        ctx.close()
    ctx = browser.new_context(); pg = ctx.new_page(); errs = []
    pg.on('pageerror', lambda e: errs.append(str(e)))
    pg.goto('file://%s/index.html' % root)
    # The home page keeps it simple: the tools by stage, with no search box and no "How the tools connect".
    check(pg.locator('#q, input[type=search]').count() == 0 and pg.locator('#workflows').count() == 0 and pg.locator('a[href="#workflows"]').count() == 0, 'the home page has no search box or "How the tools connect"')
    check(pg.locator('.tool:visible').count() == len(TOOLS) and pg.locator('#finder').count() == 0 and 'Jump to' not in pg.inner_text('body'), 'every tool shows, with no "Jump to" links')
    if pg.viewport_size['width'] > 900:
        intro, start = pg.evaluate("[document.querySelector('.intro h1').getBoundingClientRect(), document.querySelector('.start').getBoundingClientRect()].map(r => [r.left, r.bottom, r.top])")
        check(start[2] > intro[1] and abs(start[0] - intro[0]) < 2, 'the Start here box sits under the intro, not beside it')
        widths = pg.evaluate("['.bar', '.intro > div > p', '.start', 'footer p', '.stage'].map(q => Math.round(document.querySelector(q).getBoundingClientRect().width))")
        check(max(widths) - min(widths) <= 2, 'the header, intro, Start here box, footer and tools are all the same width (%s)' % widths)
    pg.click('.tool h4 a >> nth=0'); pg.wait_for_load_state('load')
    check('/tools/people/' in pg.url and pg.title().startswith('People'), 'a tool opens from the home page')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

# A 2x2 PNG, for adding a photo without any image files in the repo.
TINY_PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAFklEQVR4nGP8z8DAwMDAxMDAwMDAAAANHQEDK+mmyAAAAABJRU5ErkJggg==')

def test_people(browser, fake):
    # People: everyone in the film in one list, with Paste a list and the subject tracker kept in step.
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'people', fake)
    open_sample(pg, fake)
    check(pg.locator('#rows .row').count() == len(original['people']), 'lists everyone in the project')
    check('Doris Kemp' in pg.inner_text('#looseList'), 'lists subjects who are not here yet')
    pg.click('#looseList [data-link]')
    check(pg.locator('#rows .row').count() == len(original['people']) + 1 and 'Doris Kemp' in pg.inner_text('#rows'), 'Add to People brings a subject in')
    pg.click('#pasteBtn')
    pg.fill('#oftPasteText', 'Maria Chen, subject\n- Sam Ito, cinematographer\nAna Reyes, producer\nMaria Chen')
    pg.wait_for_timeout(100)
    boxes = pg.locator('#oftPasteRows input')
    check(boxes.count() == 4 and [boxes.nth(i).is_checked() for i in range(4)] == [True, True, False, False] and 'Already in the project' in pg.inner_text('#oftPasteRows') and 'Listed twice' in pg.inner_text('#oftPasteRows'),
          'Paste a list shows every row, with people already here and repeats unticked')
    check(pg.inner_text('#oftPasteAdd') == 'Add 2 people', 'and says how many it will add')
    pg.click('#oftPasteAdd'); pg.wait_for_timeout(200)
    check(pg.locator('#rows .row').count() == len(original['people']) + 3, 'adds the ticked people')
    pg.click('[data-filter="subject"]')
    check('Maria Chen' in pg.inner_text('#rows') and 'Sam Ito' not in pg.inner_text('#rows'), 'someone pasted as a subject is a subject')
    pg.click('[data-filter="all"]')
    pg.click('#rows [data-edit="person-ana-reyes"]')
    pg.click('#deleteBtn'); pg.wait_for_timeout(200)
    check(pg.is_visible('#editor') and "can't be removed" in pg.inner_text('#toast'), "someone another tool uses can't be removed")
    pg.fill('#f-roles', 'Producer, Director')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    sam = pg.locator('#rows .row', has_text='Sam Ito').get_attribute('data-id')
    pg.click('#rows [data-edit="%s"]' % sam)
    pg.once('dialog', lambda d: d.accept())
    pg.click('#deleteBtn'); pg.wait_for_timeout(200)
    check('Sam Ito' not in pg.inner_text('#rows'), 'someone no tool uses can be removed')
    data = saved_project(pg, fake)
    maria = next(x for x in data['people'] if x['name'] == 'Maria Chen')
    ana = next(x for x in data['people'] if x['id'] == 'person-ana-reyes')
    doris = next(x for x in data['subjects'] if x['name'] == 'Doris Kemp')
    check(any(x.get('personId') == maria['id'] for x in data['subjects']) and doris.get('personId') in [x['id'] for x in data['people']], 'the subject tracker is kept in step')
    check(ana['roles'] == ['Producer', 'Director'] and ana['email'] == 'ana@example.org', 'editing keeps the rest of the record')
    check(data['locations'] == original['locations'] and data['contracts'] == original['contracts'], "other tools' data is unchanged")
    check(not errs, 'no page errors %s' % errs)
    ctx.close()
    # The home page's People part links here to paste a list.
    ctx, pg, errs = new_page(browser, 'people', fake)
    pg.goto(pg.url.split('#')[0] + '#paste'); pg.reload(); pg.wait_for_timeout(700)
    check(pg.is_visible('#oftPaste') and '#' not in pg.url, 'a #paste link opens Paste a list')
    ctx.close()


def test_location_places(browser, fake):
    # Locations: every place in the film, with its scouts, and Paste a list.
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'location-scout', fake)
    open_sample(pg, fake)
    check(pg.locator('#places .row').count() == len(original['locations']) and 'Not scouted yet' in pg.inner_text('[data-place="location-hammond-house"]'), 'lists every place, with what its scouts found')
    check('Scout' in pg.inner_text('[data-place="location-riverside-levee"]') and pg.locator('[data-place="location-riverside-levee"] [data-edit]').count() >= 1, "a place shows its scouts")
    pg.click('[data-place="location-hammond-house"] [data-scout]')
    check(pg.is_visible('#editor') and pg.input_value('#f-location') == 'location-hammond-house', 'Add a scout starts a scout of that place')
    pg.click('#editorCancel')
    pg.click('#pastePlacesBtn')
    pg.fill('#oftPasteText', 'Boat launch, River Road\nCounty archive\nRiverside levee')
    pg.wait_for_timeout(100)
    pg.click('#oftPasteAdd'); pg.wait_for_timeout(200)
    check(pg.locator('#places .row').count() == len(original['locations']) + 2 and 'River Road' in pg.inner_text('#places'), 'Paste a list adds new places, not ones already here')
    pg.click('[data-place-edit="location-grain-elevator"]')
    check('Used in' in pg.inner_text('#placeUsed'), 'editing a place says where else it is used')
    pg.fill('#pl-city', 'Riverside'); pg.click('#placeSave'); pg.wait_for_timeout(200)
    boat = pg.locator('#places .row', has_text='Boat launch').get_attribute('data-place')
    pg.click('[data-place-edit="%s"]' % boat)
    pg.once('dialog', lambda d: d.accept())
    pg.click('#placeDelete'); pg.wait_for_timeout(200)
    check('Boat launch' not in pg.inner_text('#places'), 'a place nothing uses can be removed')
    data = saved_project(pg, fake)
    el = next(l for l in data['locations'] if l['id'] == 'location-grain-elevator')
    check(el['city'] == 'Riverside' and el['name'] == next(l for l in original['locations'] if l['id'] == 'location-grain-elevator')['name'] and any(l['name'] == 'County archive' for l in data['locations']), 'places are saved in the project')
    check(data['scouts'] == original['scouts'] and data['people'] == original['people'], "scouts and other tools' data are unchanged")
    check(not errs, 'no page errors %s' % errs)
    ctx.close()


def test_location_scout(browser, fake):
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'location-scout', fake)
    open_sample(pg, fake)
    check(pg.locator('#rows .row').count() == 2 and 'No location release yet' in pg.inner_text('[data-id="scout-levee"]') and 'Location release signed' in pg.inner_text('[data-id="scout-elevator"]'),
          'lists scouts with their location release')
    check('Hammond house' in pg.inner_text('#todo'), 'lists places with no scout')
    pg.click('[data-filter="maybe"]')
    check(pg.locator('#rows .row').count() == 1, 'filters by verdict')
    pg.click('[data-filter="all"]')

    pg.click('[data-scout="location-hammond-house"]')
    check(pg.input_value('#f-location') == 'location-hammond-house' and 'waiting for signature' in pg.inner_text('#relNote'), 'scouting a listed place shows its release')
    pg.set_input_files('#photoInput', files=[{'name': 'porch.png', 'mimeType': 'image/png', 'buffer': TINY_PNG}])
    pg.wait_for_function("document.querySelectorAll('#photos .photo').length === 1")
    pg.fill('#photos [data-caption="0"]', 'The porch at noon')
    pg.fill('#f-power', 'Kitchen outlets'); pg.select_option('#f-verdict', 'good')
    pg.fill('#f-folder', 'scouts/hammond house')
    pg.set_input_files('#linkInput', files=[{'name': 'kitchen.png', 'mimeType': 'image/png', 'buffer': TINY_PNG}])
    pg.wait_for_function("document.querySelectorAll('#photos .photo').length === 2")
    check('scouts/hammond house/kitchen.png' in pg.inner_text('#photos .photo.linked'), 'links a photo in the project folder, with a preview')
    pg.fill('#f-lat', '40.7128'); pg.fill('#f-lng', '-74.006'); pg.fill('#f-sunDate', '2026-06-21'); pg.fill('#f-utc', '-4'); pg.wait_for_timeout(100)
    sun = pg.inner_text('#sun')
    check('Sunrise' in sun and '5:26' in sun and '8:31' in sun and 'NE' in sun and '73° up' in sun, "shows the sun's path for the day")
    pg.click('#checklistBtn'); pg.uncheck('#ckBuiltIn input[value="restrooms"]'); pg.click('#ckAdd'); pg.locator('#ckExtra input').last.fill('Drone rules'); pg.click('#checklistForm button[type=submit]'); pg.wait_for_timeout(100)
    check(not pg.is_visible('#f-restrooms') and pg.is_visible('#extraFields input'), 'changes the scout checklist')
    pg.locator('#extraFields input').first.fill('No drones within 5 miles of the airport')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check(pg.locator('#rows .row').count() == 3 and pg.locator('[data-id] img.thumb').count() == 3 and 'Every place' in pg.inner_text('#todo'), 'adds a scout with a photo')

    pg.click('#addBtn')
    pg.select_option('#f-location', '__new')
    pg.fill('#f-locName', 'Boat launch'); pg.fill('#f-locAddress', 'River Road')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check('Boat launch' in pg.inner_text('#rows'), 'a new place is added with its scout')

    pg.click('[data-edit="scout-levee"]')
    pg.click('#photos [data-delphoto="0"]')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    with pg.expect_download() as d:
        pg.click('#csvBtn')
    rows = list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
    check(rows[0][:3] == ['Location', 'Address', 'Scouted on'] and len(rows) == 5, 'CSV lists every scout')
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    check(pg.locator('#report .r-scout').count() == 4 and pg.locator('#report .r-photos img').count() == 3, 'prints a report for each scout, with photos')
    rep = pg.inner_text('#report')
    check('Drone rules' in rep and 'Full size: scouts/hammond house/kitchen.png' in rep and 'Sunrise' in rep, 'the report has the checklist, the linked photo and the sun')
    data = saved_project(pg, fake)
    sc = {s['locationId']: s for s in data['scouts']}
    photo = next(a for a in data['assets'] if a['id'] == sc['location-hammond-house']['photoIds'][0])
    newloc = next(l for l in data['locations'] if l['name'] == 'Boat launch')
    check(photo['type'] == 'scout photo' and photo['data'].startswith('data:image/jpeg') and photo['caption'] == 'The porch at noon', 'the photo is saved in the project file')
    linked = next(a for a in data['assets'] if a['id'] == sc['location-hammond-house']['photoIds'][1])
    check(linked['relativePath'] == 'scouts/hammond house/kitchen.png' and 'data' not in linked and linked['thumb'].startswith('data:image/jpeg'), 'a linked photo keeps its path and a preview, not the image')
    hh = sc['location-hammond-house']
    check(hh['latitude'] == 40.7128 and hh['utcOffset'] == -4 and hh['sunDate'] == '2026-06-21' and list(hh['checklist'].values()) == ['No drones within 5 miles of the airport'] and data['scoutChecklist']['hidden'] == ['restrooms'], 'saves the coordinates, the checklist and its answers')
    check('photoIds' not in sc['location-riverside-levee'] and not any(a['id'] == 'asset-scout-levee-1' for a in data['assets']) and newloc['address'] == 'River Road' and newloc['id'] in sc,
          'a removed photo is gone, and the new place is in the project')
    check(data['contracts'] == original['contracts'] and data['budget'] == original['budget'], "other tools' data is unchanged")
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

# Pins the page's clock to a date, so checks that depend on what's coming up don't change with the day the tests run.
def fixed_today(iso):
    return "(() => { const T = new Date('%sT12:00:00').getTime(); const D = Date; class F extends D { constructor(...a) { super(...(a.length ? a : [T])); } static now() { return T; } } window.Date = F; })();" % iso

def test_gear_list(browser, fake):
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'gear-list', fake, fixed_today('2026-11-01'))
    pg.on('dialog', lambda d: d.accept())
    open_sample(pg, fake)
    check(pg.locator('#gearView .row').count() == 8 and 'Rented from Northside Camera Rental' in pg.inner_text('[data-id="gear-primes"]'), 'lists gear by department, with where it comes from')
    sums = pg.inner_text('#sums')
    check('$10,520' in sums and '$360' in sums and '$455' in sums, 'totals owned value and rentals for the days packed')

    pg.click('#addBtn')
    pg.fill('#f-name', 'Slider'); pg.select_option('#f-dept', 'grip'); pg.select_option('#f-source', 'rental')
    check(pg.inner_text('#fromLabel') == 'Rental house', 'asks for the rental house when the gear is rented')
    pg.fill('#f-from', 'Bright Line Grip'); pg.fill('#f-day', '40'); pg.fill('#f-week', '160'); pg.fill('#f-value', '1200'); pg.fill('#f-serial', 'BLG-0981')
    pg.fill('#f-kit', 'A camera kit'); pg.fill('#f-bought', '2025-03-01'); pg.fill('#f-price', '900'); pg.fill('#f-receipt', 'receipts/slider.pdf')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    pg.click('[data-edit="gear-primes"]'); pg.fill('#f-kit', 'A camera kit')
    pg.select_option('#f-outTo', index=0); pg.fill('#f-outDue', '2026-10-30'); pg.click('#outBtn')
    check('Out with' in pg.inner_text('#outNow') and pg.is_visible('#inBtn'), 'checks gear out to a person')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check('was due back Oct 30, 2026' in pg.inner_text('[data-id="gear-primes"]') and pg.is_visible('#outCard'), 'flags gear that was due back')
    pg.click('[data-edit="gear-primes"]'); pg.click('#inBtn')
    check(not pg.is_visible('#outNow') and 'Nov 1, 2026' in pg.inner_text('#outLog'), 'checks it back in, keeping a log')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check(not pg.is_visible('#outCard'), 'nothing is out once it is back')
    slider = pg.locator('#gearView .row:has-text("Slider")')
    check(slider.count() == 1 and 'Not in a package yet' in slider.inner_text(), 'adds gear')

    pg.click('#addPkgBtn')
    check(pg.is_disabled('#p-day option[value="shootday-nov-1"]'), "a day that has a package can't get a second one")
    pg.select_option('#p-day', 'shootday-mar-1'); pg.select_option('#p-copy', 'package-nov-1')
    check(pg.locator('#picks input:checked').count() == 6, 'starts a package from another day')
    pg.check('#picks [data-kit="A camera kit"]')
    check(pg.is_checked('#picks input[value="%s"]' % slider.get_attribute('data-id')) and pg.is_checked('#picks input[value="gear-primes"]'), 'packs a whole kit at once')
    pg.click('#pkgForm button[type="submit"]'); pg.wait_for_timeout(200)
    check(pg.is_visible('#pkgView') and pg.locator('#pkgs .pkg').count() == 3 and 'Leon at the grain elevator' in pg.inner_text('#pkgs'), 'adds a package for a shoot day')
    check('$630' in pg.inner_text('#sums'), 'rental costs follow the days packed, at the cheaper of day or week rates')

    pg.select_option('#printSel', 'package-nov-1')
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    r = pg.inner_text('#report')
    check('Load-out: Hammond house interview' in r and 'NCR-PR-1107' in r and 'Out' in r and 'Boom pole' not in r, 'prints a load-out checklist for a package')
    pg.click('#scheduleBtn'); pg.wait_for_timeout(200)
    r = pg.inner_text('#report')
    check('Equipment schedule' in r and 'FX6-0042117' in r and '$10,520' in r and 'Rented' in r, 'prints the insurance schedule with values and serial numbers')
    check('Mar 1, 2025, $900' in r and 'Receipt: receipts/slider.pdf' in r, 'the insurance schedule has purchase dates, prices and receipts')

    pg.click('#gearViewBtn')
    pg.click('[data-edit="gear-boom"]'); pg.click('#deleteBtn'); pg.wait_for_timeout(200)
    with pg.expect_download() as d:
        pg.click('#csvBtn')
    rows = list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
    check(rows[0][:3] == ['Item', 'Department', 'How many'] and len(rows) == 9, 'CSV lists every item')
    data = saved_project(pg, fake)
    g = data['gear']
    new = next(i for i in g['items'] if i['name'] == 'Slider')
    pk = {p['id']: p for p in g['packages']}
    mar = next(p for p in g['packages'] if p.get('shootDayId') == 'shootday-mar-1')
    check(new['source'] == 'rental' and new['dayRate'] == 40 and new['department'] == 'grip' and new['id'] in mar['itemIds'] and 'gear-primes' in mar['itemIds'],
          'the new gear and package are saved')
    check('gear-boom' not in pk['package-may-1']['itemIds'] and not any(i['id'] == 'gear-boom' for i in g['items']), 'removed gear leaves its packages')
    primes = next(i for i in g['items'] if i['id'] == 'gear-primes')
    check(new['kit'] == 'A camera kit' and new['purchaseDate'] == '2025-03-01' and new['purchasePrice'] == 900 and new['receipt'] == 'receipts/slider.pdf'
          and 'checkout' not in primes and primes['checkoutLog'][0]['back'] == '2026-11-01' and primes['checkoutLog'][0]['due'] == '2026-10-30', 'saves kits, purchase records and the check-out log')
    check(data['contracts'] == original['contracts'] and data['shootDays'] == original['shootDays'], 'other data is unchanged')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_coi_permits(browser, fake):
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'coi-permit-tracker', fake, fixed_today('2026-11-01'))
    open_sample(pg, fake)
    check(pg.locator('#rows .row').count() == 3, 'lists certificates and permits')
    days = pg.inner_text('#days')
    check('requested since' in days and 'No certificate logged for Bright Line Grip' in days and pg.inner_text('#daysCount') == '2 to sort out', 'flags what is missing before each shoot day')
    check('Northside Camera Rental' in pg.inner_text('#soon') and 'Bright Line Grip' in pg.inner_text('#vendors'), 'lists what expires soon, and rental houses from the gear list without a certificate')

    pg.click('#vendors [data-vendor="Bright Line Grip"]')
    check(pg.input_value('#f-party') == 'Bright Line Grip' and pg.input_value('#f-type') == 'certificate of insurance' and pg.is_visible('#f-named') and not pg.is_visible('#f-conditions'), 'starts a certificate for the rental house')
    pg.fill('#f-named', 'Bright Line Grip, additional insured'); pg.fill('#f-expires', '2027-01-31')
    pg.fill('[data-req="equipment"]', '250000'); pg.fill('[data-has="equipment"]', '100000'); pg.fill('[data-req="generalEach"]', '1000000'); pg.fill('[data-has="generalEach"]', '1000000')
    pg.set_input_files('#scanInput', files=[{'name': 'bl coi.pdf', 'mimeType': 'application/pdf', 'buffer': b'%PDF-1.4 sample'}])
    check(pg.input_value('#f-status') == 'received', 'attaching a scan marks it received')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check('Every rental house has a certificate' in pg.inner_text('#vendors'), 'the rental house is covered')
    bl = pg.locator('#rows .row:has-text("Bright Line Grip")')
    check('Below what Bright Line Grip requires: rented equipment $250,000, the certificate shows $100,000' in bl.inner_text() and 'below what they require for rented equipment' in pg.inner_text('#days'), "checks the certificate against the vendor's required limits")
    bl.locator('[data-edit]').click(); pg.fill('[data-has="equipment"]', '250000'); pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check('Meets the required limits' in pg.inner_text('#rows .row:has-text("Bright Line Grip")'), 'a certificate that meets them is marked')

    pg.click('#days [data-loc="location-grain-elevator"]')
    check(pg.input_value('#f-type') == 'permit' and pg.is_checked('#locPicks input[value="location-grain-elevator"]') and pg.is_checked('#dayPicks input[value="shootday-mar-1"]'),
          'starts a permit for the location and day')
    pg.fill('#f-party', 'County film office'); pg.fill('#f-ref', 'CF-27-112'); pg.fill('#f-conditions', 'Weekdays only'); pg.select_option('#f-status', 'applied')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    pg.click('[data-edit="contract-coi-hammond-house"]'); pg.select_option('#f-status', 'received'); pg.fill('#f-expires', '2026-11-30')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check(pg.inner_text('#daysCount') == '1 to sort out' and 'County film office: applied for' in pg.inner_text('#days'), 'the checks follow what changed')
    pg.click('[data-filter="permit"]')
    check(pg.locator('#rows .row').count() == 2, 'filters to permits')

    pg.click('#printBtn'); pg.wait_for_timeout(200)
    r = pg.inner_text('#report')
    check('Before each shoot day' in r and 'Missing' in r and 'CF-27-112' in r and 'Weekdays only' in r, 'prints the shoot-day check')
    with pg.expect_download() as d:
        pg.click('#csvBtn')
    rows = list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
    check(rows[0][:3] == ['Type', 'Vendor or issuing office', 'Status'] and len(rows) == 6, 'CSV lists every certificate and permit')
    data = saved_project(pg, fake)
    cs = {c['id']: c for c in data['contracts']}
    bl = next(c for c in cs.values() if c.get('vendor') == 'Bright Line Grip')
    scan = next(a for a in data['assets'] if a['id'] == bl['assetIds'][0])
    permit = next(c for c in cs.values() if c.get('issuer') == 'County film office')
    check(bl['status'] == 'received' and bl['receivedDate'] == '2026-11-01' and scan['type'] == 'certificate scan' and scan['relativePath'] == 'certificates-and-permits/bl coi.pdf',
          'the certificate and its scan are saved')
    check(permit['type'] == 'permit' and permit['locationIds'] == ['location-grain-elevator'] and permit['shootDayIds'] == ['shootday-mar-1'] and permit['requestedDate'] == '2026-11-01' and 'namedOn' not in permit,
          'the permit is saved, linked to the location and day')
    check(cs['contract-coi-hammond-house']['receivedDate'] == '2026-11-01', 'marking a certificate received records the date')
    check(bl['required'] == {'generalEach': 1000000, 'equipment': 250000} and bl['limits'] == {'generalEach': 1000000, 'equipment': 250000}, "saves the vendor's requirements and the certificate's limits")
    others = lambda d: [c for c in d['contracts'] if c.get('type') not in ('certificate of insurance', 'permit')]
    check(others(data) == others(original) and data['gear'] == original['gear'], 'other contracts and data are unchanged')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_travel_sheet(browser, fake):
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'travel-sheet', fake, fixed_today('2026-11-01'))
    open_sample(pg, fake)
    check(pg.locator('#rows .row').count() == 1 and 'Anniversary shoot' in pg.inner_text('#cal') and 'Spring flood trip' not in pg.inner_text('#cal'), 'lists trips, and trips in the shooting calendar without a sheet')
    pg.click('#cal [data-block="Anniversary shoot"]')
    check(pg.input_value('#f-name') == 'Anniversary shoot' and pg.input_value('#f-start') == '2026-11-10' and pg.input_value('#f-end') == '2026-11-11'
          and pg.is_checked('#peoplePicks input[value="person-ruth-hammond"]') and pg.is_checked('#locPicks input[value="location-hammond-house"]'), 'a trip from the calendar starts with its dates, people and places')
    check(pg.is_visible('#hospNote'), "offers the hospital from a call sheet")
    pg.click('#hospBtn')
    check(pg.input_value('#f-hname').startswith('Riverside Community Hospital'), 'uses the call sheet hospital')
    pg.click('[data-add="legs"]')
    pg.select_option('#legs-0-kind', 'flight'); pg.fill('#legs-0-date', '2026-11-09'); pg.fill('#legs-0-from', 'MSP'); pg.fill('#legs-0-to', 'ONT'); pg.fill('#legs-0-number', 'EA 88')
    pg.fill('#legs-0-departs', '07:00'); pg.fill('#legs-0-arrives', '08:45'); pg.fill('#legs-0-departZone', 'America/Chicago'); pg.fill('#legs-0-arriveZone', 'America/Los_Angeles')
    pg.check('#legs [data-who][value="person-teo-ramirez"]')
    pg.fill('#f-zone', 'America/Los_Angeles')
    pg.click('[data-add="docs"]'); pg.select_option('#docs-0-personId', 'person-teo-ramirez'); pg.fill('#docs-0-passportNumber', 'X1234567'); pg.fill('#docs-0-passportExpires', '2027-02-01')
    pg.click('[data-add="stays"]'); pg.fill('#stays-0-name', 'Mission Lodge (fictional)'); pg.fill('#stays-0-checkIn', '2026-11-09')
    pg.click('[data-add="contacts"]')
    pg.fill('#f-emergency', '911')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    row = pg.inner_text('#rows .row:has-text("Anniversary shoot")')
    check("Teo Ramirez's passport expires Feb 1, 2027, less than six months after the trip" in row, 'flags a passport that runs out too soon after the trip')
    here = pg.evaluate("-new Date('2026-11-10T12:00').getTimezoneOffset()")
    check(here == -480 or ('Los Angeles is' in row and "this computer's time" in row), "says how far the trip's time zone is from this computer's")
    no_travel = row.split('No travel for')[1].split('\n')[0] if 'No travel for' in row else ''
    check('Lena Ward' in no_travel and 'Ruth Hammond' in no_travel and 'Teo' not in no_travel and 'No hospital' not in row, 'flags people going with no travel')
    trip_id = pg.locator('#rows .row:has-text("Anniversary shoot")').get_attribute('data-id')
    pg.select_option('#printSel', trip_id); pg.select_option('#printWho', 'person-teo-ramirez')
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    r = pg.inner_text('#report')
    check('Anniversary shoot: Teo Ramirez' in r and 'MSP to ONT' in r and 'Emergency: 911' in r and 'Ruth reads from the diary' in r, "prints one person's sheet with their travel and shoot days")
    check('07:00 Chicago time' in r and 'arrives 08:45 Los Angeles time' in r and '3 hours 45 minutes door to door' in r and 'clocks go back 2 hours' in r, 'shows the time zones a leg crosses')
    check('X1234567' not in r, 'passport details are left off unless asked for')
    pg.check('#printDocs'); pg.click('#printBtn'); pg.wait_for_timeout(200)
    check('Passports and visas' in pg.inner_text('#report') and 'X1234567' in pg.inner_text('#report'), 'prints passport details when asked')
    pg.uncheck('#printDocs')
    pg.select_option('#printWho', 'person-lena-ward'); pg.click('#printBtn'); pg.wait_for_timeout(200)
    check('MSP to ONT' not in pg.inner_text('#report') and 'Mission Lodge' in pg.inner_text('#report'), "leaves out travel that isn't theirs")
    with pg.expect_download() as d:
        pg.click('#csvBtn')
    rows = list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
    check(rows[0][:3] == ['Trip', 'Type', 'Date'] and len(rows) == 8, 'CSV lists travel, stays and contacts')
    data = saved_project(pg, fake)
    t = next(x for x in data['trips'] if x.get('block') == 'Anniversary shoot')
    check(t['legs'][0]['personIds'] == ['person-teo-ramirez'] and t['legs'][0]['id'] and t['stays'][0]['checkIn'] == '2026-11-09' and 'contacts' not in t and t['emergencyNumber'] == '911',
          'the trip is saved, and empty rows are dropped')
    check(t['timeZone'] == 'America/Los_Angeles' and t['legs'][0]['arriveZone'] == 'America/Los_Angeles' and t['docs'][0]['personId'] == 'person-teo-ramirez' and t['docs'][0]['passportNumber'] == 'X1234567'
          and not any('X1234567' in ','.join(r) for r in rows), 'saves time zones and documents, and keeps passport numbers out of the CSV')
    check(data['trips'][0] == original['trips'][0] and data['shootDays'] == original['shootDays'], 'other data is unchanged')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_risk_plan(browser, fake):
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'risk-plan', fake, fixed_today('2026-11-01'))
    open_sample(pg, fake)
    check('2 rated high' in pg.inner_text('#rows') and pg.inner_text('#uncCount') == '3', 'flags high hazards, and shoot days no plan covers')
    pg.click('#uncovered [data-day="shootday-nov-1"]')
    check(pg.input_value('#f-title') == 'Anniversary shoot' and pg.is_checked('#locPicks input[value="location-hammond-house"]') and pg.locator('#escalation .item').count() == 3 and pg.locator('#hospitals .item').count() == 1,
          'a plan from a shoot day starts with its places, call sheet hospitals and default check-in steps')
    pg.click('[data-add="hazards"]')
    pg.fill('#hazards-0-hazard', 'Heat'); pg.locator('#hazards-0-hazard').dispatch_event('change')
    check(pg.input_value('#hazards-0-controls').startswith('Water and shade'), 'a common hazard suggests what to do')
    pg.select_option('#hazards-0-likelihood', '3'); pg.select_option('#hazards-0-impact', '2'); pg.select_option('#hazards-0-ownerId', 'person-lena-ward')
    check('High (6)' in pg.inner_text('#hazards legend'), 'rates the hazard')
    pg.click('#fromSheetsBtn'); pg.wait_for_timeout(100)
    check(pg.locator('#hospitals .item').count() == 1, "doesn't add the same hospital twice")
    pg.fill('#f-ciTimes', '08:00, 20:00'); pg.fill('#f-ciWho', 'Sam Okafor')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check(pg.inner_text('#uncCount') == '1', 'the new plan covers its days')
    plan_id = pg.locator('#rows .row:has-text("Anniversary shoot")').get_attribute('data-id')
    pg.select_option('#printSel', plan_id)
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    r = pg.inner_text('#report')
    check('If someone misses a check-in' in r and 'Heat' in r and 'Riverside Community Hospital' in r and 'Risk assessment' not in r, 'prints the crew copy')
    pg.click('#insurerBtn'); pg.wait_for_timeout(200)
    r = pg.inner_text('#report')
    check('Risk assessment' in r and 'High (6)' in r and 'Signed for the production' in r and 'Lena Ward' in r, "prints the insurer's copy")
    pg.select_option('#printSel', plan_id); pg.wait_for_timeout(100)
    pg.select_option('#logStatus', 'missed'); pg.fill('#logNote', 'No word from the boat'); pg.click('#logBtn'); pg.wait_for_timeout(200)
    check('Missed check-in: Everyone' in pg.inner_text('[data-id="%s"]' % plan_id) and 'No word from the boat' in pg.inner_text('#logList'), 'logs a missed check-in and flags the plan')
    pg.click('#logList [data-resolve]'); pg.wait_for_timeout(200)
    check('Missed check-in' not in pg.inner_text('[data-id="%s"]' % plan_id), 'marks them safe')
    pg.click('#medBtn')
    pg.locator('#medPeople [data-med="blood"]').first.fill('O negative'); pg.locator('#medPeople [data-med="allergies"]').first.fill('Penicillin')
    pg.fill('#medPass', 'levee-1952')
    with pg.expect_download() as d:
        pg.click('#medSaveBtn')
    med_text = open(d.value.path(), encoding='utf-8').read()
    med = json.loads(med_text)
    check(med['format'] == 'oft-medical' and 'locked' in med and 'O negative' not in med_text and 'Penicillin' not in med_text, 'saves medical details to their own locked file')
    pg.locator('#medPeople [data-med="blood"]').first.fill('')
    pg.set_input_files('#medInput', files=[{'name': 'medical.json', 'mimeType': 'application/json', 'buffer': med_text.encode()}]); pg.wait_for_timeout(300)
    pg.fill('#medUnlockPass', 'wrong'); pg.click('#medUnlockBtn'); pg.wait_for_timeout(400)
    check(pg.is_visible('#medLocked'), "the wrong passphrase doesn't open it")
    pg.fill('#medUnlockPass', 'levee-1952'); pg.click('#medUnlockBtn'); pg.wait_for_timeout(600)
    check(pg.locator('#medPeople [data-med="blood"]').first.input_value() == 'O negative', 'opens the locked file with the passphrase')
    pg.click('#medClose')
    with pg.expect_download() as d:
        pg.click('#csvBtn')
    rows = list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
    check(rows[0][:3] == ['Plan', 'Kind of shoot', 'Hazard'] and len(rows) == 5, 'CSV lists every hazard')
    data = saved_project(pg, fake)
    p = next(x for x in data['riskPlans'] if x['id'] == plan_id)
    h = p['hazards'][0]
    check(h['likelihood'] == 3 and h['impact'] == 2 and h['ownerId'] == 'person-lena-ward' and len(p['checkIns']['escalation']) == 3 and p['checkIns']['times'] == '08:00, 20:00' and 'escalation' not in p,
          'the plan is saved with its hazards and check-ins')
    check(data['riskPlans'][0] == original['riskPlans'][0] and data['people'] == original['people'], 'other data is unchanged')
    check(p['checkInLog'][0]['status'] == 'missed' and p['checkInLog'][0]['resolved'] and 'O negative' not in json.dumps(data) and 'Penicillin' not in json.dumps(data), 'the check-in log is saved, and medical details stay out of the project file')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_security_checklist(browser, fake):
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'security-checklist', fake, fixed_today('2026-05-01'))
    open_sample(pg, fake)
    check(pg.inner_text('#count') == '29 items · 4 people' and '3 of 29' in pg.inner_text('#progress'), 'shows the checklist and who has done what')
    check('Spring flood trip starts in 10 days' in pg.inner_text('#oftReminders') and 'Go through the checklist again' in pg.inner_text('#oftReminders'), 'reminds you to check again before a trip')
    pg.click('#oftReminders [data-rem-dismiss]'); pg.wait_for_timeout(100)
    check(pg.is_hidden('#oftReminders'), 'dismisses the trip reminder')
    pg.click('#highBtn'); pg.wait_for_timeout(100)
    check(pg.inner_text('#count').startswith('36 items') and pg.locator('.high-note').count() == 6, 'a high-risk shoot adds items and notes')
    pg.select_option('#whoSel', 'person-lena-ward')
    pg.check('#chk-dev-phone'); pg.wait_for_timeout(100)
    check('2 of 36' in pg.inner_text('#progress li:has-text("Lena Ward")'), 'ticks an item off for one person')
    pg.click('[data-hide="phy-lost"]'); pg.wait_for_timeout(100)
    check(pg.is_visible('#hiddenLine') and pg.inner_text('#count').startswith('35 items'), 'sets aside an item')
    pg.click('#addBtn'); pg.fill('#f-text', 'Agree a code word for when someone can’t talk freely'); pg.select_option('#f-section', 'borders'); pg.check('#f-high')
    pg.click('#editorSubmit'); pg.wait_for_timeout(100)
    check('Agree a code word' in pg.inner_text('#sections') and pg.inner_text('#count').startswith('36 items'), 'adds your own item')
    pg.click('#addBtn'); pg.fill('#f-text', 'Register the drone with the aviation office before you fly'); pg.select_option('#f-section', 'borders'); pg.fill('#f-place', 'Riverside')
    pg.click('#editorSubmit'); pg.wait_for_timeout(100)
    check(pg.is_visible('#placeField') and pg.locator('#sections .tag:has-text("Riverside")').count() == 1, 'adds an item for a country or border')
    with pg.expect_download() as d:
        pg.click('#listSaveBtn')
    shared = json.loads(open(d.value.path(), encoding='utf-8').read())
    check(shared['format'] == 'oft-list' and shared['kind'] == 'security-checklist' and shared['items'][-1]['place'] == 'Riverside', 'saves your items as a list to share')
    lst = d.value.path().parent / 'border-list.json'
    shared['items'] = [{'text': 'Print the permit letter in both languages', 'section': 'borders', 'place': 'Lowwater crossing'}] + shared['items'][-1:]
    lst.write_text(json.dumps(shared))
    with pg.expect_file_chooser() as fc:
        pg.click('#listOpenBtn')
    fc.value.set_files(str(lst)); pg.wait_for_selector('#oftListDialog[open]')
    check(pg.locator('#oftListItems input:disabled').count() == 1, 'marks items already on the checklist')
    pg.click('#oftListAdd'); pg.wait_for_timeout(200)
    pg.select_option('#placeSel', 'Lowwater crossing'); pg.wait_for_timeout(100)
    check('Print the permit letter' in pg.inner_text('#sections') and 'Register the drone' not in pg.inner_text('#sections') and pg.inner_text('#count').startswith('37 items'), 'shows the items for one country or border')
    pg.select_option('#placeSel', '')
    pg.click('#crewBtn'); pg.click('#crewFromShoot')
    check(pg.is_checked('#crewPicks input[value="person-teo-ramirez"]') and not pg.is_checked('#crewPicks input[value="person-ruth-hammond"]'), 'ticks the crew, not people on camera')
    pg.check('#crewPicks input[value="person-sam-okafor"]'); pg.click('#crewForm button[type="submit"]'); pg.wait_for_timeout(100)
    pg.fill('#planNotes', 'Signal only.'); pg.locator('#planNotes').dispatch_event('change')
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    r = pg.inner_text('#report')
    check('High-risk shoot:' in r and 'Sam Okafor' in r and '✓' in r and 'Signal only.' in r, 'prints the checklist with a tick for each person')
    with pg.expect_download() as d:
        pg.click('#csvBtn')
    rows = list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
    check(rows[0] == ['Section', 'Item', 'For high-risk shoots', 'Country or border', 'Person', 'Done'] and len(rows) == 1 + 38 * 5, 'CSV has a row for each item and person')
    data = saved_project(pg, fake)
    sec = data['security']
    check(sec['level'] == 'high' and 'person-lena-ward' in sec['done']['dev-phone'] and sec['hidden'] == ['phy-lost'] and len(sec['items']) == 4 and sec['items'][1]['high'] is True and sec['items'][2]['place'] == 'Riverside' and sec['tripChecks'] == [{'id': 'trip-spring-flood', 'dismissedReminders': ['trip:2026-05-11']}]
          and 'person-sam-okafor' in sec['personIds'] and sec['notes'] == 'Signal only.', 'the checklist is saved')
    check(data['people'] == original['people'] and data['trips'] == original['trips'], 'other data is unchanged')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_camera_sound(browser, fake):
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'camera-sound-reports', fake, fixed_today('2026-11-01'))
    open_sample(pg, fake)
    check(pg.locator('#days .row').count() == 2 and 'A001C001 to A001C004' in pg.inner_text('#days') and pg.inner_text('#missCount') == '1', 'lists reports by day, and shoot days with none')
    pg.click('#missing [data-day="shootday-may-2"]')
    check(pg.input_value('#f-roll') == 'A002' and pg.input_value('#f-device') == 'A camera' and pg.input_value('#f-codec') == 'ProRes 422 HQ' and pg.input_value('#f-date') == '2026-05-13' and not pg.is_visible('#sheetNote'),
          'a new report takes the next card name and the last settings')
    pg.click('[data-add="clips"]'); pg.fill('#clips-0-clip', 'A002C001'); pg.fill('#clips-0-subject', 'Levee crew'); pg.check('#clips-0-good')
    pg.fill('#f-path', 'footage/2026-05-13/A002'); pg.check('#f-backed')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check('Every shoot day so far has a report' in pg.inner_text('#missing'), 'the day now has a report')
    pg.click('#addSoundBtn')
    check(pg.input_value('#f-kind') == 'sound' and pg.input_value('#f-roll') == 'S002' and pg.is_visible('#f-layout') and not pg.is_visible('#f-codec'), 'a sound report asks for sound settings')
    pg.select_option('#f-day', 'shootday-may-1')
    check(pg.is_visible('#sheetNote') and 'Day 1 of 2' in pg.inner_text('#sheetNote'), 'links to the call sheet for the day')
    pg.click('[data-add="clips"]')
    check(pg.input_value('#clips-0-lens') == '1 mix, 2 boom, 3 lav (Daniel)', 'a new file starts with the track layout')
    pg.fill('#clips-0-clip', 'S002T01'); pg.fill('#clips-0-tc', '13:10:00:00'); pg.fill('#clips-0-tcOut', '13:45:00:00')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check('3 of 4 clips matched to sound' in pg.inner_text('[data-id="report-a001"]'), 'matches camera clips to sound files by timecode')
    pg.select_option('#printSel', 'day:shootday-may-1')
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    r = pg.inner_text('#report')
    check('Camera report: A001' in r and 'Sound report: S002' in r and 'Day 1 of 2' in r and 'A002' not in r, "prints a day's reports")
    check('S001 / S001T01' in r and 'S002 / S002T01' in r and 'A001 / A001C003, A001 / A001C004' in r, 'the reports show which sound file goes with each clip, and the other way round')
    with pg.expect_download() as d:
        pg.click('#csvBtn')
    rows = list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
    check(rows[0][:4] == ['Date', 'Shoot day', 'Report', 'Card or roll'] and len(rows) == 9, 'CSV for the edit has a row for each clip and file')
    sync = {r[8]: r[-1] for r in rows[1:]}
    check(rows[0][-1] == 'Synced with' and sync['A001C001'] == 'S001 / S001T01' and sync['A001C002'] == '' and sync['S002T01'] == 'A001 / A001C003; A001 / A001C004', 'the CSV says what each clip syncs with')
    data = saved_project(pg, fake)
    rs = {r['roll']: r for r in data['mediaReports']}
    a = next(x for x in data['assets'] if x['id'] == rs['A002']['assetId'])
    check(rs['A002']['shootDayId'] == 'shootday-may-2' and 'callSheetId' not in rs['A002'] and rs['A002']['backedUp'] is True and rs['A002']['clips'][0]['good'] is True
          and a['type'] == 'camera card' and a['relativePath'] == 'footage/2026-05-13/A002', 'the camera report and its card are saved')
    check(rs['S002']['kind'] == 'sound' and rs['S002']['callSheetId'] == 'callsheet-day-1' and 'codec' not in rs['S002'] and rs['S002']['trackLayout'], 'the sound report is saved')
    check(data['interviews'] == original['interviews'] and data['callSheets'] == original['callSheets'], 'other data is unchanged')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_interview_log(browser, fake):
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'interview-log', fake, fixed_today('2026-11-01'))
    open_sample(pg, fake)
    daniel = pg.inner_text('[data-id="interview-daniel"]')
    check(pg.locator('#rows .row').count() == 3 and 'No release on file' in daniel and 'Cards A001, S001' in daniel and 'Release pending' in pg.inner_text('[data-id="interview-leon"]'),
          'lists interviews with their cards and release status')
    pg.click('[data-edit="interview-ruth"]')
    check('Release signed' in pg.inner_text('#releaseNote') and pg.input_value('#f-day') == 'shootday-nov-1' and pg.input_value('#f-loc') == 'location-hammond-house', 'opens a planned interview with its release, day and place')
    pg.fill('#f-cards', 'A010, S010')
    pg.click('[data-add="moments"]'); pg.fill('#moments-0-tc', '00:42:10'); pg.fill('#moments-0-text', 'Reads the entry from the night of the flood'); pg.select_option('#moments-0-beatId', 'beat-ruth-diary'); pg.check('#moments-0-fav')
    pg.click('[data-add="moments"]'); pg.fill('#moments-1-tc', '00:05:00'); pg.fill('#moments-1-text', 'The house she grew up in')
    pg.click('[data-add="moments"]'); pg.fill('#moments-2-tc', '5 min'); pg.fill('#moments-2-text', 'Shows the diary to camera')
    pg.fill('#f-transcript', 'transcripts/ruth-hammond.docx')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check(pg.is_visible('#editor'), 'a badly formed timecode is refused')
    pg.fill('#moments-2-tc', '01:02:03')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    ruth = pg.inner_text('[data-id="interview-ruth"]')
    check('Done' in ruth and '3 moments, 1 ★' in ruth and 'Transcript' in ruth and 'A010' in ruth, 'logging moments marks the interview done')
    pg.select_option('#printSel', 'interview-ruth'); pg.check('#favOnly')
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    r = pg.inner_text('#report')
    check('Reads the entry' in r and 'The house she grew up in' not in r and 'Why she kept the diary secret' in r, 'prints favorites with their story beat')
    pg.uncheck('#favOnly'); pg.click('#printBtn'); pg.wait_for_timeout(200)
    r = pg.inner_text('#report')
    check(r.index('The house she grew up in') < r.index('Reads the entry') < r.index('Shows the diary'), 'prints moments in timecode order')
    with pg.expect_download() as d:
        pg.click('#csvBtn')
    rows = list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
    check(rows[0][:5] == ['Interview', 'Date', 'Location', 'Cards', 'Timecode'] and len(rows) == 7 and [x[4] for x in rows if x[0] == 'Ruth Hammond'] == ['00:05:00', '00:42:10', '01:02:03'],
          'CSV for the paper edit lists every moment in order')
    pg.click('#addBtn'); pg.select_option('#f-person', '__name'); pg.fill('#f-name', 'Neighbor on Mill Road'); pg.fill('#f-date', '2026-05-13')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check('Neighbor on Mill Road' in pg.inner_text('#todo'), 'lists interviews filmed but not logged')
    pg.click('#soNewBtn'); pg.fill('#so-title', 'The night the levee broke')
    check(pg.locator('#soPick [data-soadd]').count() == 3, 'offers the favorite moments from every interview')
    pg.click('#soPick [data-soadd^="interview-ruth|"]'); pg.click('#soPick [data-soadd="interview-daniel|moment-daniel-1"]')
    pg.locator('#soOrder [data-k="1"] [data-somove="-1"]').click()
    check(pg.locator('#soOrder li').nth(0).inner_text().startswith('Daniel Okafor') and pg.locator('#soPick [data-soadd]').count() == 1, 'adds moments from two interviews and puts them in order')
    with pg.expect_download() as d:
        pg.click('#soCsvBtn')
    so_rows = list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
    check(so_rows[0][:3] == ['Order', 'Interview', 'Date'] and [r[1] for r in so_rows[1:]] == ['Daniel Okafor', 'Ruth Hammond'], 'exports the string-out in order')
    pg.click('#soPrintBtn'); pg.wait_for_timeout(200)
    check('String-out: The night the levee broke' in pg.inner_text('#report') and 'Reads the entry' in pg.inner_text('#report'), 'prints the string-out')
    pg.click('#soForm button[type=submit]'); pg.wait_for_timeout(200)
    check('The night the levee broke' in pg.inner_text('#soList') and '2 moments from 2 interviews' in pg.inner_text('#soList'), 'saves the string-out')
    data = saved_project(pg, fake)
    check(data['stringOuts'][0]['title'] == 'The night the levee broke' and data['stringOuts'][0]['items'][0] == {'interviewId': 'interview-daniel', 'momentId': 'moment-daniel-1'}, 'string-outs are saved by interview and moment')
    iv = {i['id']: i for i in data['interviews']}
    ruth = iv['interview-ruth']
    t = next(a for a in data['assets'] if a['id'] == ruth['transcriptAssetId'])
    check(ruth['status'] == 'done' and ruth['cards'] == 'A010, S010' and ruth['moments'][0]['beatId'] == 'beat-ruth-diary' and ruth['moments'][0]['fav'] is True and 'locationId' not in ruth
          and t['type'] == 'transcript' and t['relativePath'] == 'transcripts/ruth-hammond.docx', 'the log is saved on the interview')
    orig = next(i for i in original['interviews'] if i['id'] == 'interview-ruth')
    check(ruth['questions'] == orig['questions'] and ruth['beats'] == orig['beats'] and ruth['goal'] == orig['goal'], 'the plan from interview prep is kept')
    check(any(i.get('name') == 'Neighbor on Mill Road' for i in iv.values()) and data['contracts'] == original['contracts'], 'a new interview is saved and other data is unchanged')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_footage_log(browser, fake):
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'footage-log', fake)
    pg.on('dialog', lambda d: d.accept())
    open_sample(pg, fake)
    check(pg.locator('#rows .row').count() == 4, 'lists the clips')
    pg.select_option('#fPerson', 'person-daniel-okafor')
    check(pg.locator('#rows .row').count() == 2, 'finds clips by who is in them')
    pg.select_option('#fPerson', ''); pg.fill('#q', 'sandbags')
    check(pg.locator('#rows .row').count() == 1 and 'A002C001' in pg.inner_text('#rows'), 'finds clips by words')
    pg.fill('#q', '')
    pg.click('#rows .row:has-text("A002C001") [data-edit]')
    pg.click('#addMomBtn'); pg.locator('#moms .m-tc').nth(0).fill('09:15:20:00'); pg.locator('#moms .m-text').nth(0).fill('A heron lands on the levee post'); pg.locator('#moms .m-topics').nth(0).fill('wildlife')
    pg.click('#addMomBtn'); pg.locator('#moms .m-tc').nth(1).fill('09:02:00:00'); pg.locator('#moms .m-text').nth(1).fill('Truck backs up to the sandbag pile')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check('2 moments' in pg.inner_text('#rows .row:has-text("A002C001")'), 'tags moments inside a clip')
    pg.fill('#q', 'heron')
    check(pg.locator('#rows .row').count() == 1 and 'A002C001' in pg.inner_text('#rows'), 'finds a clip by what happens in it')
    pg.fill('#q', ''); pg.select_option('#fTopic', 'wildlife')
    check(pg.locator('#rows .row').count() == 1, "finds a clip by a moment's topic")
    pg.select_option('#fTopic', '')
    with pg.expect_download() as d:
        pg.click('#momCsvBtn')
    mrows = list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
    check(mrows[0][:4] == ['File Name', 'Card', 'Clip starts', 'Timecode'] and [r[3] for r in mrows[1:]] == ['09:02:00:00', '09:15:20:00'], 'exports the moments in timecode order')
    pg.click('#importBtn'); pg.click('#reportsBtn'); pg.wait_for_timeout(200)
    row = pg.locator('#rows .row:has-text("A001C004")')
    check(pg.locator('#rows .row').count() == 5 and row.count() == 1 and '★★★★☆' in row.inner_text() and 'Sandbags at the levee gate' in row.inner_text(), 'imports the clips from camera reports that are not in the log')
    pg.click('#importBtn'); pg.fill('#folderPrefix', 'footage/day3')
    folder = pathlib.Path(tempfile.mkdtemp()) / 'B001'
    folder.mkdir()
    (folder / 'B001C001.MOV').write_bytes(b'x'); (folder / 'notes.txt').write_bytes(b'x')
    pg.set_input_files('#folderInput', str(folder))
    pg.wait_for_timeout(200)
    check(pg.locator('#rows .row').count() == 6 and pg.locator('#rows .row:has-text("notes.txt")').count() == 0, 'imports the video files in a folder and skips the rest')
    csv_in = 'File Name,Clip Directory,Description,People,Keywords,Rating\r\nB001C002.MOV,footage/day3,Ruth at the window,"Ruth Hammond, Jo Nobody",diary,3\r\nA001C001.mov,footage/2026-05-12/A001,,,,\r\n'
    pg.click('#importBtn'); pg.set_input_files('#csvInput', files=[{'name': 'clips.csv', 'mimeType': 'text/csv', 'buffer': csv_in.encode()}]); pg.wait_for_timeout(300)
    b2 = pg.locator('#rows .row:has-text("B001C002")')
    check(pg.locator('#rows .row').count() == 7 and 'Ruth Hammond' in b2.inner_text() and 'diary' in b2.inner_text() and '★★★☆☆' in b2.inner_text(), 'imports a CSV, matching people by name and skipping clips already logged')
    for name in ['B001C001', 'B001C002']:
        pg.check('#rows .row:has-text("%s") [data-sel]' % name)
    check(pg.is_visible('#selbar') and '2 selected' in pg.inner_text('#selCount'), 'selects several clips')
    pg.click('#tagSelBtn'); pg.select_option('#t-place', 'location-hammond-house'); pg.fill('#t-topics', 'day three'); pg.select_option('#t-rating', '2'); pg.click('#tagSubmit'); pg.wait_for_timeout(200)
    check('Hammond house' in pg.inner_text('#rows .row:has-text("B001C001")') and 'day three' in pg.inner_text('#rows .row:has-text("B001C002")'), 'tags several clips at once')
    pg.click('[data-edit="clip-a001c003"]'); pg.check('#rating input[value="4"]'); pg.fill('#f-topics', 'river, b-roll, high water'); pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    pg.select_option('#fRating', '4')
    check(pg.locator('#rows .row').count() == 4, 'filters by rating')
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    check('Footage log' in pg.inner_text('#report') and '★★★★ and up' in pg.inner_text('#report') and 'A001C003.mov' in pg.inner_text('#report'), 'prints the clips shown')
    pg.select_option('#fRating', '0')
    with pg.expect_download() as d:
        pg.click('#csvBtn')
    rows = list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
    check(rows[0][:3] == ['File Name', 'Clip Directory', 'Date'] and len(rows) == 8 and ['A001C001.mov', 'footage/2026-05-12/A001'] == rows[1][:2], 'CSV has a row for each clip, with its folder')
    data = saved_project(pg, fake)
    a2 = next(a for a in data['assets'] if a.get('moments'))
    check([m['tc'] for m in a2['moments']] == ['09:02:00:00', '09:15:20:00'] and a2['moments'][1]['topics'] == ['wildlife'] and a2['moments'][0]['id'], 'saves the moments with the clip')
    cl = {a['name']: a for a in data['assets'] if a.get('type') == 'clip'}
    check(cl['B001C001.MOV']['relativePath'] == 'footage/day3/B001/B001C001.MOV' and cl['B001C001.MOV']['locationIds'] == ['location-hammond-house'] and cl['B001C001.MOV']['rating'] == 2
          and cl['B001C002.MOV']['personIds'] == ['person-ruth-hammond'] and 'Jo Nobody' in cl['B001C002.MOV']['notes'] and cl['A001C003.mov']['rating'] == 4 and cl['A001C004']['mediaReportId'] == 'report-a001',
          'the clips are saved as assets')
    check([a for a in data['assets'] if a.get('type') != 'clip'] == [a for a in original['assets'] if a.get('type') != 'clip'] and data['mediaReports'] == original['mediaReports'], 'other assets and data are unchanged')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

VTT_SAMPLE = 'WEBVTT\n\n00:00:01.000 --> 00:00:04.500\n<v Ruth Hammond>I kept it under the floorboards.\n\n00:00:05.000 --> 00:00:09.000\n<v Ruth Hammond>Nobody asked, so I never said.\n\n00:00:10.000 --> 00:00:12.000\n<v Lena Ward>Will you read it?\n'

def open_data(pg, fake, data):
    if fake:
        pg.evaluate('t => window.__file.text = t', json.dumps(data)); pg.click('#openBtn')
    else:
        pg.set_input_files('#fileInput', files=[{'name': 'p.oft.json', 'mimeType': 'application/json', 'buffer': json.dumps(data).encode()}])
    pg.wait_for_function("document.getElementById('filmMeta').textContent.trim() !== ''")


def download_text(pg, selector):
    with pg.expect_download() as d:
        pg.click(selector)
    return d.value.suggested_filename, open(d.value.path(), encoding='utf-8', newline='').read()


def test_titling_exports(browser, fake):
    # Supers for titling tools, with places and later appearances, and the credits as a crawl sheet and FCPXML titles.
    import xml.etree.ElementTree as ET
    ctx, pg, errs = new_page(browser, 'name-supers', fake)
    open_sample(pg, fake)
    pg.click('[data-edit="super-ruth"]')
    pg.fill('#f-also', '01:30:00:00')
    pg.click('#editorSubmit'); pg.wait_for_timeout(150)
    pg.click('#addBtn')
    pg.select_option('#f-kind', 'place')
    check(pg.is_hidden('#f-personField') and pg.inner_text('#f-nameLabel') == 'Place on screen', 'a super can be for a place')
    pg.fill('#f-name', 'Riverside, Iowa'); pg.fill('#f-title', 'Spring 1965'); pg.fill('#f-tc', '01:00:30:00')
    pg.click('#editorSubmit'); pg.wait_for_timeout(150)
    pg.select_option('#tFps', '23.976'); pg.select_option('#tFormat', 'srt')
    _, srt = download_text(pg, '#titlesBtn')
    check(srt.count('-->') == 6 and srt.startswith('1\r\n00:00:30,030 --> 00:00:35,035\r\nRiverside, Iowa\r\nSpring 1965') and srt.count('Ruth Hammond') == 2, 'exports SRT with every appearance (%s)' % srt[:120])
    pg.select_option('#tFormat', 'subcap')
    _, sc = download_text(pg, '#titlesBtn')
    check(sc.startswith('@ This file written with the Avid Caption plugin') and '<begin subtitles>' in sc and '01:02:14:08 01:02:19:08\r\nRuth Hammond\r\nRetired schoolteacher, Riverside' in sc, 'exports Avid SubCap')
    pg.select_option('#tFormat', 'fcpxml')
    _, fx = download_text(pg, '#titlesBtn')
    ts = ET.fromstring(fx.split('\n', 2)[2]).findall('.//title')
    check(len(ts) == 6 and all(t.get('lane') == '1' for t in ts) and ts[0].find('text/text-style').text == 'Riverside, Iowa\nSpring 1965', 'exports FCPXML titles')
    rows = csv_of(pg)
    h = rows[0]
    ruth = next(r for r in rows if r[1] == 'Ruth Hammond'); place = next(r for r in rows if r[1] == 'Riverside, Iowa')
    check(h[-2:] == ['Also appears', 'Kind'] and ruth[h.index('Also appears')] == '01:30:00:00' and place[h.index('Kind')] == 'A place', 'the CSV has later appearances and the kind')
    data = saved_project(pg, fake)
    e = {x.get('name') or x.get('personId'): x for x in data['supers']['entries']}
    check(e['Riverside, Iowa']['kind'] == 'place' and e['person-ruth-hammond']['alsoAppears'] == ['01:30:00:00'] and 'kind' not in e['person-ruth-hammond'], 'saves the kind and later appearances')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

    ctx, pg, errs = new_page(browser, 'credits-builder', fake)
    open_sample(pg, fake)
    pg.click('[data-edit="credit-dp"]')
    pg.fill('#f-billing', '1')
    pg.click('#editorSubmit'); pg.wait_for_timeout(150)
    pg.click('#exportBtn')
    pg.check('input[name=layout][value=sheet]')
    check(pg.inner_text('#exportPreview').startswith('Section,Kind,Credit,Name,Size,Own card,Billing'), 'previews the crawl sheet')
    with pg.expect_download() as d:
        pg.click('#downloadTxtBtn')
    rows = list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
    credits = [r for r in rows if r[1] == 'Credit' and r[2]]
    check(d.value.suggested_filename.endswith('-crawl-sheet.csv') and credits[0][2] == 'Director of photography' and credits[0][6] == '1' and credits[1][2] == 'Directed by', 'billing puts a credit first under its heading (%s)' % credits[:2])
    pg.click('#exportBtn')
    pg.check('input[name=layout][value=fcpxml]')
    with pg.expect_download() as d:
        pg.click('#downloadTxtBtn')
    fx = open(d.value.path(), encoding='utf-8').read()
    ts = ET.fromstring(fx.split('\n', 2)[2]).findall('.//title')
    crawl = ts[-1].find('text/text-style').text
    check(len(ts) >= 1 and 'Director of photography' in crawl and crawl.index('Director of photography') < crawl.index('Directed by'), 'exports the credits as FCPXML titles')
    data = saved_project(pg, fake)
    check(next(x for x in data['credits']['entries'] if x['id'] == 'credit-dp')['billing'] == 1, 'saves the billing')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()


def office_parts(path):
    # Every part of a Word or PowerPoint file, checked to be well-formed XML.
    import zipfile, xml.etree.ElementTree as ET
    z = zipfile.ZipFile(path)
    parts = {n: z.read(n) for n in z.namelist()}
    bad = [n for n, b in parts.items() if (n.endswith('.xml') or n.endswith('.rels')) and not _parses(b)]
    return parts, bad


def _parses(b):
    import xml.etree.ElementTree as ET
    try:
        ET.fromstring(b)
        return True
    except ET.ParseError:
        return False


def test_office_exports(browser, fake):
    # The pitch deck to PowerPoint, and the call sheet and treatment to Word, opened and read back.
    ctx, pg, errs = new_page(browser, 'pitch-deck', fake)
    open_sample(pg, fake)
    with pg.expect_download() as d:
        pg.click('#pptxBtn')
    parts, bad = office_parts(d.value.path())
    pres = parts['ppt/presentation.xml'].decode()
    slides = sorted(n for n in parts if re.match(r'ppt/slides/slide\d+\.xml$', n))
    shown = [x for x in json.loads(sample)['pitchDeck']['slides'] if not x.get('hidden')]
    allxml = ''.join(parts[n].decode() for n in slides)
    check(d.value.suggested_filename.endswith('.pptx') and not bad and pres.count('<p:sldId ') == len(shown) == len(slides) and 'sldSz cx="12192000"' in pres, 'exports a PowerPoint file with each slide that is shown (%s)' % bad)
    check('The River Keeps' in parts['ppt/slides/slide1.xml'].decode() and any(n.startswith('ppt/media/') for n in parts) and 'r:embed=' in parts['ppt/slides/slide1.xml'].decode()
          and 'Director of photography: Teo Ramirez' in allxml and 'The story' in allxml and 'Contact' not in allxml, 'the slides keep their text and pictures, and the team comes from the project')
    check('/ppt/slides/slide%d.xml' % len(slides) in parts['[Content_Types].xml'].decode(), 'every slide is listed in the package')
    try:
        import pptx
        check(len(pptx.Presentation(d.value.path()).slides) == len(shown), 'python-pptx opens the deck')
    except ImportError:
        pass
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

    ctx, pg, errs = new_page(browser, 'call-sheet', fake)
    open_sample(pg, fake)
    pg.locator('[data-id]').first.click(); pg.wait_for_timeout(200)
    with pg.expect_download() as d:
        pg.click('#docxBtn')
    parts, bad = office_parts(d.value.path())
    body = parts['word/document.xml'].decode()
    check(d.value.suggested_filename.endswith('.docx') and not bad and 'Call sheet' in body and 'General call' in body and '<w:tbl>' in body and 'w:val="Heading1"/></w:pPr><w:r><w:t xml:space="preserve">Crew and cast' in body,
          'exports the call sheet to Word with its headings and tables')
    try:
        import docx
        check(any(t.rows for t in docx.Document(d.value.path()).tables), 'python-docx opens the call sheet')
    except ImportError:
        pass
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

    ctx, pg, errs = new_page(browser, 'treatment-builder', fake)
    open_sample(pg, fake)
    with pg.expect_download() as d:
        pg.click('#docxBtn')
    parts, bad = office_parts(d.value.path())
    body = parts['word/document.xml'].decode()
    check(not bad and 'w:val="Title"/></w:pPr><w:r><w:t xml:space="preserve">The River Keeps' in body and 'Ruth Hammond kept a diary' in body, 'exports the treatment to Word')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()


def test_cue_sheet_series(browser, fake):
    # Episodes, reels and the electronic filing layout in the music cue sheet.
    ctx, pg, errs = new_page(browser, 'music-cue-sheet', fake)
    open_sample(pg, fake)
    check(pg.is_hidden('#sheetFor'), 'no episode picker without episodes')
    pg.click('#seriesBtn')
    pg.click('#epAddBtn'); pg.fill('#epRows .ep-row:nth-child(1) .ep-t', 'Pilot')
    pg.click('#epAddBtn'); pg.fill('#epRows .ep-row:nth-child(2) .ep-t', 'The levee')
    pg.check('#reelSplit'); pg.fill('#reelStarts', '00:00:00:00, 00:10:00:00')
    pg.click('#seriesForm button[type=submit]'); pg.wait_for_timeout(150)
    check(pg.is_visible('#sheetFor') and pg.locator('#sheetFor option').count() == 3, 'the cue sheet can be for the whole series or one episode')
    pg.click('tr[data-id="sample-09"] .el-name')
    check(pg.is_visible('#f-episodeField'), 'a cue can be given its episode')
    pg.select_option('#f-episode', label='Episode 1: Pilot')
    pg.click('#editorSubmit'); pg.wait_for_timeout(150)
    pg.select_option('#sheetFor', label='Episode 1: Pilot')
    check(pg.locator('#rows tr[data-id]').count() == 1, 'one episode shows only its cues')
    pg.click('#printBtn'); pg.wait_for_timeout(150)
    r = pg.inner_text('#report')
    check('Music cue sheet, Episode 1: Pilot' in r and 'Main Title' in r and 'Levee at Night' not in r, 'prints the episode cue sheet')
    pg.select_option('#sheetFor', '')
    pg.click('#printBtn'); pg.wait_for_timeout(150)
    r = pg.inner_text('#report')
    check('Reel 1' in r and 'Reel 2' in r and r.index('Reel 1') < r.index('Levee at Night') < r.index('Reel 2') < r.index('Muddy Water Hymn'), 'splits the printed cue sheet by reel')
    rows = csv_of(pg)
    h = rows[0]
    hymn = next(x for x in rows if x[2] == 'Muddy Water Hymn')
    main = next(x for x in rows if x[2].startswith('The River Keeps'))
    check(h[-2:] == ['Reel', 'Episode'] and hymn[h.index('Reel')] == '2' and main[h.index('Episode')] == 'Episode 1: Pilot', 'the CSV has the reel and episode')
    pg.click('#filingBtn')
    check(pg.is_visible('#filingDialog') and pg.inner_text('#filingMissing') == 'The template needs a category.', 'filing asks for the template\'s details and says what\'s missing')
    filing = csv_of(pg, '#filingCsvBtn')
    fh = filing[0]
    check(fh[:6] == ['Production', 'Episode', 'Reel', 'Seq', 'Cue number', 'Cue title'] and 'Interested party' in fh and 'Share %' in fh, 'exports the electronic filing layout')
    roles = [x[fh.index('Role code')] for x in filing[1:] if x[fh.index('Cue title')] == 'Muddy Water Hymn']
    check(len(filing) == 1 + 3 + 2 + 2 + 1 + 2 + 3 and roles[:3] == ['C', 'A', 'E'], 'one row for each writer and publisher on each cue (%d rows, %s)' % (len(filing), roles))
    # The ASCAP and BMI template: the same sheet and cells as theirs, one row for each writer and publisher.
    pg.click('#filingBtn'); pg.select_option('#fl-category', 'Movie'); pg.select_option('#fl-version', 'Theatrical'); pg.fill('#fl-network', 'Festival')
    with pg.expect_download() as d:
        pg.click('#filingXlsxBtn')
    sheet = xlsx_cells(d.value.path())
    seq = [r for r in range(20, 80) if sheet.get('A%d' % r)]
    hymn_row = next(r for r in seq if sheet.get('B%d' % r) == 'Muddy Water Hymn')
    check(d.value.suggested_filename.endswith('-cue-sheet-ascap-bmi.xlsx') and sheet.get('A15') == 'S_pesD3-6-2' and sheet.get('R19') == 'Shares' and sheet.get('L19') == 'Role'
          and sheet.get('D9') == 'Movie' and sheet.get('D10') == 'Theatrical' and sheet.get('D11') == 'Festival', 'exports the ASCAP and BMI template, with the filing details on top')
    check(sheet.get('L%d' % hymn_row) == 'Composer' and sheet.get('N%d' % hymn_row) and sheet.get('L%d' % (hymn_row + 2)) == 'Publisher' and sheet.get('O%d' % (hymn_row + 2))
          and not sheet.get('A%d' % (hymn_row + 1)) and 0 < float(sheet.get('R%d' % hymn_row)) <= 1, 'one row for each writer and publisher, names split for writers and shares as fractions')
    check(int(sheet.get('J%d' % hymn_row)) * 60 + int(sheet.get('K%d' % hymn_row)) > 0 and sheet.get('D14') is not None, 'gives each cue its duration and adds up the music')
    data = saved_project(pg, fake)
    mc = data['musicCueSheet']
    check(mc.get('filing', {}).get('category') == 'Movie' and mc['filing'].get('version') == 'Theatrical', 'saves the filing details')
    cue = next(e for e in data['thirdPartyElements'] if e['id'] == 'sample-09')
    check([e.get('title') for e in mc['episodes']] == ['Pilot', 'The levee'] and mc['splitByReel'] is True and mc['reelStarts'] == ['00:00:00:00', '00:10:00:00'] and cue['music']['episodeId'] == mc['episodes'][0]['id'],
          'saves the episodes, reels and the cue episode')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()


def test_edit_exports(browser, fake):
    # Files for editing apps: an ALE from the footage log, FCPXML, Premiere XML and EDLs from the paper edit, and QC markers.
    import xml.etree.ElementTree as ET
    ctx, pg, errs = new_page(browser, 'footage-log', fake)
    open_sample(pg, fake)
    name, ale = download_text(pg, '#aleBtn')
    lines = ale.split('\r\n')
    cols = lines[lines.index('Column') + 1].split('\t')
    row = dict(zip(cols, next(l for l in lines if l.startswith('A001C001\t')).split('\t')))
    check(name.endswith('.ale') and lines[0] == 'Heading' and 'FPS\t23.976' in lines and cols[:6] == ['Name', 'Tracks', 'Start', 'End', 'Tape', 'Source File'],
          'the footage log exports an Avid ALE')
    check(row['Start'] == '08:04:10:00' and row['End'] == '08:30:48:10' and row['Tape'] == 'A001' and row['Source File'] == 'A001C001.mov' and 'levee' in row['Description'] and row['Rating'] == '5',
          'each clip has its timecodes, card and log (%s)' % row)
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

    d = json.loads(sample)
    d['paperEdit']['scenes'][1]['bites'][0]['speaker'] = 'Lena Ward'
    ctx, pg, errs = new_page(browser, 'paper-edit', fake)
    open_data(pg, fake, d)
    check(pg.is_hidden('#dropBox'), 'drop frame is only offered at 29.97 and 59.94')
    _, fx = download_text(pg, '#fcpxmlBtn')
    root_ = ET.fromstring(fx.split('\n', 2)[2])
    spine = root_.find('.//spine')
    clips = spine.findall('asset-clip')
    check(root_.get('version') == '1.9' and root_.find('.//format').get('frameDuration') == '1001/24000s' and len(clips) == 3 and clips[0].get('start') == '%d/24000s' % ((8 * 3600 + 4 * 60 + 10) * 24 * 1001 + round(10.2 * 24000 / 1001) * 1001)
          and root_.find('.//asset').find('media-rep').get('src').endswith('footage/2026-05-12/A001/A001C001.mov'), 'exports FCPXML with each bite at its source timecode')
    pg.select_option('#audioMode', 'separate')
    _, fx = download_text(pg, '#fcpxmlBtn')
    clips = ET.fromstring(fx.split('\n', 2)[2]).find('.//spine').findall('asset-clip')
    lanes = [c.find('asset-clip').get('lane') for c in clips]
    check(all(c.get('srcEnable') == 'video' for c in clips) and lanes == ['-1', '-2', '-1'], 'separate audio goes on its own lane for each speaker (%s)' % lanes)
    _, xm = download_text(pg, '#xmemlBtn')
    seq = ET.fromstring(xm.split('\n', 2)[2]).find('sequence')
    vt, at = seq.find('media/video').findall('track'), seq.find('media/audio').findall('track')
    check(len(vt) == 1 and len(vt[0].findall('clipitem')) == 3 and len(at) == 4 and len(at[0].findall('clipitem')) == 2 and len(at[2].findall('clipitem')) == 1 and seq.find('timecode/string').text == '01:00:00:00',
          'exports Premiere XML with a pair of audio tracks for each speaker')
    _, edl = download_text(pg, '#edlBtn')
    ev = [l for l in edl.split('\r\n') if re.match(r'^\d{3}  ', l)]
    check(len(ev) == 6 and ' V     C ' in ev[0] and ' A     C ' in ev[1] and ' A2    C ' in ev[3], 'the EDL puts picture and sound on separate lines')
    pg.select_option('#fps', '29.97'); pg.wait_for_timeout(100)
    check(pg.is_visible('#dropBox'), 'drop frame is offered at 29.97')
    pg.check('#dropFrame'); pg.wait_for_timeout(100)
    _, edl = download_text(pg, '#edlBtn')
    ev = [l for l in edl.split('\r\n') if re.match(r'^\d{3}  ', l)]
    check('FCM: DROP FRAME' in edl and ev[0].split()[-1].count(';') == 1 and ev[0].split()[-2].startswith('01:00:00;00'), 'drop-frame edit lists use drop-frame timecode (%s)' % ev[0])
    data = saved_project(pg, fake)
    check(data['paperEdit']['dropFrame'] is True and data['paperEdit']['audio'] == 'separate' and data['paperEdit']['frameRate'] == '29.97', 'saves drop frame and the audio choice')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

    ctx, pg, errs = new_page(browser, 'qc-tracker', fake)
    open_sample(pg, fake)
    pg.select_option('#mkFps', '23.976')
    _, mk = download_text(pg, '#mkBtn')
    check('|C:ResolveColorRed |M:Major, Sound: Dialogue peaks over -10 dBTP |D:108' in mk and 'Dead pixel' not in mk and 'Caption off screen' in mk, 'exports open and disputed issues as Resolve markers')
    pg.select_option('#mkFormat', 'avid')
    _, mk = download_text(pg, '#mkBtn')
    check('QC\t01:22:40:00\tV1\tred\tMajor, Sound: Dialogue peaks over -10 dBTP\t108' in mk, 'exports an Avid marker list (%s)' % mk[:200])
    pg.select_option('#mkFormat', 'fcpxml'); pg.uncheck('#mkOpen')
    _, mk = download_text(pg, '#mkBtn')
    m = ET.fromstring(mk.split('\n', 2)[2]).findall('.//marker')
    check(len(m) == 4 and m[0].get('value').startswith('Minor, Captions'), 'exports every issue as Final Cut Pro markers when asked')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()


def test_paper_edit(browser, fake):
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'paper-edit', fake)
    pg.on('dialog', lambda d: d.accept())
    open_sample(pg, fake)
    check(pg.locator('#segs .seg').count() == 6 and pg.locator('#scenes .scene').count() == 2 and 'Running time 1:01' in pg.inner_text('#runTime'), 'shows the transcript and the scenes')
    pg.click('#addBtn')
    pg.set_input_files('#f-file', files=[{'name': 'ruth.vtt', 'mimeType': 'text/vtt', 'buffer': VTT_SAMPLE.encode()}]); pg.wait_for_timeout(200)
    check('3 lines read from ruth.vtt, with timecodes' in pg.inner_text('#parseNote') and pg.input_value('#f-name') == 'ruth', 'reads a VTT transcript')
    pg.select_option('#f-interview', 'interview-ruth')
    check(pg.input_value('#f-person') == 'person-ruth-hammond', "the interview fills in the speaker")
    pg.fill('#f-clipname', 'B001C002.mov'); pg.fill('#f-reel', 'B001'); pg.fill('#f-start', '10:00:00:00')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    segs = pg.locator('#segs .seg')
    check(segs.count() == 3 and segs.first.inner_text().startswith('10:00:01:00') and 'Ruth Hammond' in segs.first.inner_text(), 'shows source timecodes from the clip start')
    segs.nth(0).click(); segs.nth(1).click(modifiers=['Shift'])
    check('2 lines picked' in pg.inner_text('#selCount'), 'shift-click picks a run of lines')
    pg.select_option('#sceneSel', '__new'); pg.click('#addBiteBtn'); pg.wait_for_timeout(200)
    s3 = pg.locator('#scenes .scene').nth(2)
    check(pg.locator('#scenes .scene').count() == 3 and '10:00:01:00 to 10:00:09:00' in s3.inner_text() and 'Scene 3' in s3.locator('input').input_value(), 'adds the bite to a new scene with its source in and out')
    check('Scene 3' in segs.first.inner_text(), 'marks lines already in a scene')
    s3.locator('[data-bite]').click()
    pg.fill('#b-in', '10:00:01:30'); pg.click('#biteForm button[type="submit"]')
    check(pg.is_visible('#biteDialog'), 'refuses a timecode with too many frames')
    pg.fill('#b-in', '10:00:01:00'); pg.fill('#b-out', '10:00:08:12'); pg.fill('#b-note', 'Hold on her hands')
    pg.click('#biteForm button[type="submit"]'); pg.wait_for_timeout(200)
    s3.locator('input').fill('The floorboards'); s3.locator('input').dispatch_event('change'); pg.wait_for_timeout(100)
    pg.locator('#scenes .scene').nth(2).locator('[data-smove="-1"]').click(); pg.wait_for_timeout(100)
    check(pg.locator('#scenes .scene').nth(1).locator('input').input_value() == 'The floorboards', 'moves a scene up')
    pg.click('#addBtn')
    pg.set_input_files('#f-file', files=[{'name': 'notes.txt', 'mimeType': 'text/plain', 'buffer': b'Some words without times.\n\nAnother paragraph.\n'}]); pg.wait_for_timeout(200)
    check('no timecodes' in pg.inner_text('#parseNote'), 'warns about a transcript with no timecodes')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check(pg.is_visible('#untimedNote') and pg.locator('#segs .seg').count() == 2, 'imports it as paragraphs')
    import zipfile
    docx = io.BytesIO()
    with zipfile.ZipFile(docx, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml', '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
        z.writestr('word/document.xml', '<?xml version="1.0"?><w:document %s><w:body><w:p><w:r><w:t>[00:00:05] Ruth Hammond: I kept the diary</w:t></w:r><w:r><w:t xml:space="preserve"> under the floor.</w:t></w:r></w:p><w:p><w:r><w:t>[00:00:12] Ruth Hammond: Nobody knew.</w:t></w:r></w:p></w:body></w:document>' % W)
    pg.click('#addBtn')
    pg.set_input_files('#f-file', files=[{'name': 'ruth.docx', 'mimeType': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document', 'buffer': docx.getvalue()}]); pg.wait_for_timeout(400)
    check('2 lines read from ruth.docx, with timecodes' in pg.inner_text('#parseNote'), 'reads a transcript from a Word document')
    html = '<!DOCTYPE html><html><body><p><a name="ts_3000_7500_S01">S01: The water came up the stairs.</a> <a name="ts_7500_9000_S01">We waited on the roof.</a></p></body></html>'
    pg.set_input_files('#f-file', files=[{'name': 'leon.html', 'mimeType': 'text/html', 'buffer': html.encode()}]); pg.wait_for_timeout(300)
    check('2 lines read from leon.html, with timecodes' in pg.inner_text('#parseNote'), "reads noScribe's HTML with the timing it keeps for each segment")
    plain_html = '<html><body><p>[00:01:00] S00: First thing.</p><p>[00:01:20] S00: Second thing.</p></body></html>'
    pg.set_input_files('#f-file', files=[{'name': 'plain.htm', 'mimeType': 'text/html', 'buffer': plain_html.encode()}]); pg.wait_for_timeout(300)
    check('2 lines read from plain.htm, with timecodes' in pg.inner_text('#parseNote'), 'reads HTML with timestamps in the text')
    pg.click('#editorCancel')
    pg.locator('#segs .seg').first.click(); pg.select_option('#sceneSel', 'scene-shoebox'); pg.click('#addBiteBtn'); pg.wait_for_timeout(200)
    with pg.expect_download() as d:
        pg.click('#edlBtn')
    edl = open(d.value.path(), encoding='utf-8', newline='').read().split('\r\n')
    events = [l for l in edl if re.match(r'^\d{3}  ', l)]
    check(edl[0] == 'TITLE: The River Keeps paper edit' and edl[1] == 'FCM: NON-DROP FRAME' and len(events) == 4, 'the edit list has a title and one event for each timed bite')
    check(events[0] == '001  A001     AA/V  C        08:04:20:05 08:04:47:23 01:00:00:00 01:00:27:18' and '* FROM CLIP NAME: A001C001.mov' in edl, 'events keep the source timecodes and the clip name')
    check(events[1] == '002  B001     AA/V  C        10:00:01:00 10:00:08:12 01:00:27:18 01:00:35:06', 'a trimmed bite keeps its new in and out, and record times follow on')
    with pg.expect_download() as d:
        pg.click('#csvBtn')
    rows = list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
    check(rows[0][:3] == ['Scene', 'Order', 'Speaker'] and len(rows) == 6 and rows[-1][8] == '', 'CSV lists every bite; one without timecode has none')
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    r = pg.inner_text('#report')
    check('The floorboards' in r and '10:00:08:12' in r and 'Hold on her hands' in r and 'No timecode' in r, 'prints the paper edit')
    data = saved_project(pg, fake)
    pe = data['paperEdit']
    ruth = next(t for t in pe['transcripts'] if t.get('interviewId') == 'interview-ruth')
    b = next(s for s in pe['scenes'] if s['title'] == 'The floorboards')['bites'][0]
    check(len(pe['transcripts']) == 3 and ruth['segments'][0]['speaker'] == 'Ruth Hammond' and ruth['startTc'] == '10:00:00:00' and ruth['format'] == 'vtt', 'the transcript is saved')
    check(b['in'] == 1 and abs(b['out'] - 8.509) < 0.002 and b['tcOut'] == '10:00:08:12' and b['reel'] == 'B001' and b['note'] == 'Hold on her hands', 'the bite is saved with its source in and out')
    check(data['interviews'] == original['interviews'] and data['assets'] == original['assets'], 'other data is unchanged')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_structure_board(browser, fake):
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'structure-board', fake)
    pg.on('dialog', lambda d: d.accept())
    open_sample(pg, fake)
    order = lambda sel: [x.get_attribute('data-card') for x in pg.locator(sel + ' > [data-card]').all()]
    check(pg.locator('[data-card]').count() == 7 and order('#drop-tray') == ['card-leon'] and '4:13' in pg.inner_text('[data-actbox="act-1"] .time'), 'shows acts, sequences, cards and running times')
    pg.click('[data-card="card-diary-night"] [data-move="-1"]'); pg.wait_for_timeout(100)
    check(order('.drop[data-seq="sequence-1965"]') == ['card-diary-night', 'card-roof'], 'moves a card with its arrows')
    pg.drag_and_drop('[data-card="card-leon"]', '.drop[data-act="act-3"][data-seq=""]'); pg.wait_for_timeout(200)
    check(sorted(order('.drop[data-act="act-3"][data-seq=""]')) == ['card-crew', 'card-leon'] and order('#drop-tray') == [], 'drags a card into an act')
    pg.drag_and_drop('[data-card="card-leon"]', '[data-card="card-crew"]', target_position={'x': 20, 'y': 4}); pg.wait_for_timeout(200)
    check(order('.drop[data-act="act-3"][data-seq=""]') == ['card-leon', 'card-crew'], 'drops a card before another')
    pg.drag_and_drop('[data-card="card-leon"]', '[data-card="card-crew"]', target_position={'x': 20, 'y': 60}); pg.wait_for_timeout(200)
    check(order('.drop[data-act="act-3"][data-seq=""]') == ['card-crew', 'card-leon'], 'drops a card after another')
    pg.click('#threadsBtn'); pg.click('#addThreadBtn')
    pg.fill('#tn-3', 'Marcus'); pg.select_option('#tc-3', 'red'); pg.select_option('#tp-3', 'person-marcus-bell')
    pg.click('#threadForm button[type="submit"]'); pg.wait_for_timeout(100)
    check('Marcus' in pg.inner_text('#legend'), 'adds a story thread linked to a person')
    pg.click('#addBtn'); pg.fill('#f-title', 'Ruth at the window'); pg.fill('#f-time', '1:45')
    pg.select_option('#f-act', 'act-2'); pg.select_option('#f-seq', 'sequence-boxes'); pg.check('#thPicks input[value="thread-ruth"]')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    new_id = pg.locator('.drop[data-seq="sequence-boxes"] > [data-card]').last.get_attribute('data-card')
    check(len(order('.drop[data-seq="sequence-boxes"]')) == 3 and 'Ruth at the window' in pg.inner_text('[data-card="%s"]' % new_id), 'adds a card to a sequence')
    pg.select_option('#hl', 'thread-ruth')
    check(pg.locator('.card-s.dim').count() == 5, 'highlights one thread')
    pg.select_option('#hl', '')
    pg.click('[data-actbox="act-3"] [data-addseq]'); pg.wait_for_timeout(100)
    check(pg.locator('[data-actbox="act-3"] .seq').count() == 1, 'adds a sequence to an act')
    pg.click('[data-actbox="act-3"] [data-seqremove]'); pg.wait_for_timeout(100)
    check(not pg.is_visible('#fromPeBtn'), 'offers paper edit scenes only when some have no card')
    with pg.expect_download() as d:
        pg.click('#csvBtn')
    rows = list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
    check(rows[0][:4] == ['Act', 'Sequence', 'Order', 'Scene'] and len(rows) == 9 and rows[1][0] == 'Act one: the water' and rows[-1][3] == 'Leon at the grain elevator', 'CSV lists the cards in board order')
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    r = pg.inner_text('#report')
    check('Act two: what was kept' in r and 'Boxes and closets' in r and 'Ruth at the window' in r and 'Not on the board yet' not in r, 'prints the board')
    pg.click('#cardsBtn'); pg.wait_for_timeout(200)
    n_cards = pg.locator('#report .ic').count()
    first_title = pg.locator('#report .ic-title').first.inner_text()
    check(n_cards >= 3 and pg.locator('#report .ic-n').first.inner_text() == '1' and first_title.strip() != '', 'prints index cards, numbered in board order')
    data = saved_project(pg, fake)
    st = data['structure']
    check(n_cards == len(st['cards']), 'there is a card for every scene card on the board')
    ids = [c['id'] for c in st['cards']]
    new = next(c for c in st['cards'] if c['title'] == 'Ruth at the window')
    leon = next(c for c in st['cards'] if c['id'] == 'card-leon')
    check(ids.index('card-diary-night') < ids.index('card-roof') and leon['actId'] == 'act-3' and ids.index('card-crew') < ids.index('card-leon') and new['sequenceId'] == 'sequence-boxes' and new['seconds'] == 105
          and new['threadIds'] == ['thread-ruth'] and len(st['threads']) == 4 and st['threads'][3]['personId'] == 'person-marcus-bell' and len(st['sequences']) == 2, 'the board is saved')
    check(data['paperEdit'] == original['paperEdit'] and data['people'] == original['people'], 'other data is unchanged')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_cut_tracker(browser, fake):
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'cut-tracker', fake)
    pg.on('dialog', lambda d: d.accept())
    open_sample(pg, fake)
    check(pg.locator('#rows .row').count() == 3 and 'Locked cut v12' in pg.inner_text('#lockedBox') and '1 deferred' in pg.inner_text('[data-id="cut-fine-3"]'), 'lists the cuts and the locked cut')
    pg.click('[data-edit="cut-fine-3"]')
    pg.select_option('#notes-2-cardId', 'card-crew'); pg.fill('[data-start="card-crew"]', '1:00:00')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    pg.click('#addBtn')
    check(pg.input_value('#f-name') == 'Locked cut v13', 'a new cut takes the next number')
    pg.fill('#f-name', 'Fine cut 4'); pg.fill('#f-date', '2026-10-01'); pg.locator('#f-date').dispatch_event('change')
    check(pg.is_visible('#carryNote') and '1 note' in pg.inner_text('#carryText'), 'offers to carry notes still open in earlier cuts')
    check(pg.input_value('[data-start="card-crew"]') == '1:00:00', "a new cut starts with the last cut's scene starts")
    pg.fill('[data-start="card-crew"]', '1:05:30')
    pg.click('#carryBtn')
    check(pg.locator('#notes .item').count() == 1 and 'from Fine cut 3' in pg.inner_text('#notes legend'), 'carries the note in')
    check(pg.input_value('#notes-0-tc') == '1:25:30', 'a carried note moves with its scene')
    pg.fill('[data-start="card-crew"]', '1:06:00'); pg.locator('[data-start="card-crew"]').dispatch_event('input')
    check(pg.is_visible('#shiftNote'), 'offers to move carried notes when a scene start changes')
    pg.click('#shiftBtn')
    check(pg.input_value('#notes-0-tc') == '1:26:00' and not pg.is_visible('#shiftNote'), 'moves them again')
    pg.click('[data-add="screenings"]'); pg.fill('#screenings-0-date', '2026-10-05'); pg.fill('#screenings-0-audience', 'Lena and Priya')
    pg.locator('#screenings-0-audience').dispatch_event('change')
    pg.click('[data-add="notes"]'); pg.fill('#notes-1-tc', '45 min'); pg.select_option('#notes-1-cardId', 'card-secret'); pg.fill('#notes-1-text', 'Trim the pause before she answers'); pg.fill('#notes-1-from', 'Lena')
    check(pg.locator('#notes-1-screeningId option').count() == 2, 'a note can name the screening it came from')
    pg.fill('#f-rt', '1:25:10')
    pg.click('#editorSubmit'); pg.wait_for_timeout(100)
    check(pg.is_visible('#editor'), 'refuses a badly formed time in the cut')
    pg.fill('#notes-1-tc', '0:45:00')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    new = pg.locator('#rows .row:has-text("Fine cut 4")')
    check('2 to do' in new.inner_text() and '1 carried' in pg.inner_text('[data-id="cut-fine-3"]'), 'the original note is marked carried')
    new.locator('[data-edit]').click(); pg.check('#f-locked'); pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check('Fine cut 4' in pg.inner_text('#lockedBox') and 'Fine cut 4, Oct 1, 2026' in pg.inner_text('#lockedBox') and pg.locator('#rows .st-locked').count() == 1, 'locking a cut sets the project cut version')
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    r = pg.inner_text('#report')
    check('Fine cut 4: notes' in r and 'From Fine cut 3' in r and 'Trim the pause' in r and 'Why she kept it secret' in r, "prints a cut's notes")
    with pg.expect_download() as d:
        pg.click('#csvBtn')
    rows = list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
    check(rows[0][:3] == ['Cut', 'Cut date', 'Running time'] and len(rows) == 9, 'CSV lists every note')
    data = saved_project(pg, fake)
    cs = {c['id']: c for c in data['cuts']}
    f4 = next(c for c in data['cuts'] if c['name'] == 'Fine cut 4')
    old = next(n for n in cs['cut-fine-3']['notes'] if n['id'] == 'note-f3-3')
    check(old['status'] == 'carried' and old['carriedToCutId'] == f4['id'] and f4['notes'][0]['carriedFromNoteId'] == 'note-f3-3' and f4['notes'][1]['cardId'] == 'card-secret' and f4['notes'][1]['screeningId'] == f4['screenings'][0]['id'],
          'the notes and screening are saved')
    check(f4['sceneStarts'] == {'card-crew': '1:06:00'} and cs['cut-fine-3']['sceneStarts'] == {'card-crew': '1:00:00'} and f4['notes'][0]['tc'] == '1:26:00', 'scene starts are saved with each cut')
    check(f4['locked'] is True and 'locked' not in cs['cut-locked-12'] and data['project']['cutVersion'] == 'Fine cut 4, Oct 1, 2026' and data['project']['runningTime'] == '1:25:10', 'the locked cut and project are saved')
    check(data['structure'] == original['structure'] and data['contracts'] == original['contracts'], 'other data is unchanged')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_budget_actuals(browser, fake):
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'budget-to-actuals', fake)
    open_sample(pg, fake)
    check('(4)' in pg.inner_text('#addBtn') and 'Drone with operator' in pg.inner_text('#over') and '$600' in pg.inner_text('#over'), 'flags expenses to assign and lines over budget')
    check('$9,118 spent of $452,260' in pg.inner_text('#meterText'), 'totals what is spent against the budget')
    pg.click('#addBtn'); pg.select_option('#as-expense-motel', 'line-2200-10'); pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check('(3)' in pg.inner_text('#addBtn') and '$1,080.00' in pg.inner_text('tr:has([data-line="line-2200-10"])'), 'assigns an expense to its line')
    pg.click('[data-line="line-3000-16"]'); pg.fill('#l-etc', '80000'); pg.fill('#l-note', 'Two more weeks of editing'); pg.click('#lineForm button[type="submit"]'); pg.wait_for_timeout(200)
    check('$6,080 over' in pg.inner_text('tr:has([data-line="line-3000-16"])') and pg.inner_text('#overCount') == '2', 'an estimate to complete changes the variance')
    pg.fill('#asOf', '2026-05-13'); pg.locator('#asOf').dispatch_event('change'); pg.wait_for_timeout(100)
    check('$3,196 spent' in pg.inner_text('#meterText'), 'reports as of a date')
    pg.fill('#asOf', ''); pg.locator('#asOf').dispatch_event('change'); pg.wait_for_timeout(100)
    with pg.expect_download() as d:
        pg.click('#csvBtn')
    rows = list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
    drone = next(r for r in rows if r[2] == 'Drone with operator')
    check(rows[0][:4] == ['Section', 'Account', 'Line', 'Budget'] and drone[4] == '3000.00' and drone[7] == '-600.00' and rows[-1][0] == 'Total', 'CSV has every line and the total')
    pg.select_option('#perKind', 'month'); pg.fill('#perDate', '2026-05-20'); pg.locator('#perDate').dispatch_event('change'); pg.wait_for_timeout(100)
    check('May 2026' in pg.inner_text('#table thead') and pg.locator('#table thead th').count() == 9, 'adds a column for spending in one month')
    pg.fill('#saveLabel', 'All spending'); pg.click('#saveReportBtn'); pg.wait_for_timeout(100)
    pg.fill('#asOf', '2026-05-13'); pg.locator('#asOf').dispatch_event('change'); pg.wait_for_timeout(100)
    pg.click('#savedList [data-cmp]'); pg.wait_for_selector('#cmpDialog[open]')
    cmpt = pg.inner_text('#cmpTable')
    check('Drone with operator' not in cmpt and 'Total' in cmpt and '−' in cmpt and 'changed between All spending and Now' in pg.inner_text('#cmpNote'), 'compares a saved report with the report now, line by line')
    pg.click('#cmpClose')
    pg.fill('#asOf', ''); pg.locator('#asOf').dispatch_event('change'); pg.wait_for_timeout(100)
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    r = pg.inner_text('#report')
    check('Cost report' in r and 'Summary' in r and 'Two more weeks of editing' in r and 'Contingency 10%' in r, 'prints the cost report')
    check('Spent in May 2026' in r, 'prints the spending for the month')
    data = saved_project(pg, fake)
    ex = {e['id']: e for e in data['expenses']}
    check(ex['expense-motel']['budgetLineId'] == 'line-2200-10' and 'budgetLineId' not in ex['expense-lunch'] and any(e.get('lineId') == 'line-3000-16' and e['toComplete'] == 80000 for e in data['costReport']['estimates']) and 'asOf' not in data['costReport'],
          'the assignment and estimate are saved')
    check(data['costReport']['period'] == {'kind': 'month', 'start': '2026-05-20'} and data['costReport']['saved'][0]['label'] == 'All spending' and data['costReport']['saved'][0]['rows']['total']['final'] > 0, 'saves the period and the saved report')
    check(data['budget'] == original['budget'] and [e for e in data['expenses'] if e['id'] != 'expense-motel'] == [e for e in original['expenses'] if e['id'] != 'expense-motel'], 'the budget and other expenses are unchanged')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()
    # An expense with no budget account counts in the total, outside the budget.
    loose = json.loads(sample); loose['expenses'].append({'id': 'expense-loose', 'date': '2026-06-01', 'amount': 10, 'description': 'Parking'})
    ctx, pg, errs = new_page(browser, 'budget-to-actuals', False)
    pg.set_input_files('#fileInput', files=[{'name': 'p.oft.json', 'mimeType': 'application/json', 'buffer': json.dumps(loose).encode()}])
    pg.wait_for_function("document.getElementById('filmMeta').textContent.trim() !== ''")
    check(pg.is_visible('#looseCard') and 'Parking' in pg.inner_text('#loose') and '$9,128 spent' in pg.inner_text('#meterText'), 'expenses outside the budget are listed and counted')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_fair_use(browser, fake):
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'fair-use-log', fake, fixed_today('2026-11-07'))
    open_sample(pg, fake)
    row = pg.inner_text('[data-id="sample-04"]')
    check(pg.locator('#rows .row').count() == 1 and 'Ready for the attorney' in row and '4 of 4 factors written' in row and '4 seconds' in row, 'lists the elements marked fair use in the clearance log')
    check(pg.locator('#maybe li').count() == 4, 'lists elements not cleared another way')
    pg.click('#addBtn')
    check('Riverside Courier (defunct)' in pg.inner_text('#facts') and pg.is_visible('#whereWarn'), 'opens the next element with its clearance log details, and warns about countries outside the US')
    pg.select_option('#f-where', 'us')
    check(not pg.is_visible('#whereWarn'), 'no warning for the US only')
    pg.select_option('#f-where', 'outside'); pg.select_option('#f-status', 'reviewed'); pg.fill('#f-attorney', '')
    pg.click('#editorSubmit')
    check(pg.is_visible('#editor'), 'a reviewed memo needs the attorney')
    pg.fill('#f-attorney', 'J. Rivera, Esq.'); pg.fill('#f-advice', 'Comfortable with the use as cut')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check('Reviewed' in pg.inner_text('[data-id="sample-04"]'), 'saves the review')
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    r = pg.inner_text('#report')
    check(r.startswith('Not legal advice.') and 'Purpose and character of the use' in r and 'Outside the United States only' in r and 'J. Rivera, Esq.' in r, 'prints a draft memo with the notice first')
    with pg.expect_download() as d:
        pg.click('#csvBtn')
    rows = list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
    check(rows[0][:3] == ['Element', 'Type', 'Source'] and len(rows) == 2, 'CSV lists the fair use elements')
    data = saved_project(pg, fake)
    e = next(x for x in data['thirdPartyElements'] if x['id'] == 'sample-04')
    o = next(x for x in original['thirdPartyElements'] if x['id'] == 'sample-04')
    check(e['fairUse']['status'] == 'reviewed' and e['fairUse']['reviewedDate'] == '2026-11-07' and e['fairUse']['where'] == 'outside' and e['fairUse']['purpose'] == o['fairUse']['purpose'], 'the review is saved on the element')
    check({k: v for k, v in e.items() if k not in ('fairUse', 'updatedAt')} == {k: v for k, v in o.items() if k != 'fairUse'} and data['contracts'] == original['contracts'], 'the element and other data are otherwise unchanged')

    pg.click('[data-edit="sample-04"]')
    pg.select_option('#f-situation', 'historical')
    check('moment in history' in pg.inner_text('#situationHint') and pg.locator('#situationHint a[href^="https://cmsimpact.org/"]').count() == 1, 'links to the best practices statement for the kind of use')
    pg.click('#addUseBtn'); pg.locator('#uses .u-in').nth(1).fill('01:10:00:00'); pg.locator('#uses .u-out').nth(1).fill('01:10:06:00'); pg.wait_for_timeout(50)
    check('10 seconds in all' in pg.inner_text('#usesTotal'), 'adds up each place it is used')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check('in 2 places' in pg.inner_text('[data-id="sample-04"]') and 'Part of a historical sequence' in pg.inner_text('[data-id="sample-04"]'), 'shows how many places it is used, and the kind of use')
    pg.locator('#maybe [data-markfair]').first.click(); pg.wait_for_timeout(200)
    check(pg.is_visible('#editor') and pg.locator('#rows .row').count() == 2 and pg.locator('#maybe li').count() == 3, 'marks an element fair use from here')
    pg.click('#editorCancel')
    data = saved_project(pg, fake)
    e = next(x for x in data['thirdPartyElements'] if x['id'] == 'sample-04')
    check(len(e['uses']) == 2 and e['uses'][1] == {'tcIn': '01:10:00:00', 'tcOut': '01:10:06:00'} and e['fairUse']['situation'] == 'historical' and sum(1 for x in data['thirdPartyElements'] if x.get('status') == 'fair-use') == 2, 'saves the uses, the kind of use, and the newly marked element')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_license_tracker(browser, fake):
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'license-tracker', fake, fixed_today('2026-11-07'))
    pg.on('dialog', lambda d: d.accept())
    open_sample(pg, fake)
    check(pg.locator('#rows .row').count() == 3 and 'Payment due Nov 20, 2026' in pg.inner_text('#due') and '$4,850' in pg.inner_text('#fees'), 'lists licenses, what is coming up and the fees')
    pg.click('[data-filter="music"]')
    check(pg.locator('#rows .row').count() == 2, 'filters to music')
    pg.click('[data-filter="all"]')
    pg.click('#addBtn')
    pg.fill('#f-title', 'Channel 6, 1993 flood report'); pg.select_option('#f-kind', 'archival'); pg.fill('#f-licensor', 'Channel 6')
    pg.check('#elPicks input[value="sample-08"]')
    pg.fill('#f-media', 'All media'); pg.fill('#f-territory', 'Worldwide'); pg.fill('#f-term', '10 years'); pg.fill('#f-start', '2026-12-01'); pg.fill('#f-end', '2036-11-30'); pg.fill('#f-fee', '900')
    pg.click('[data-add="payments"]'); pg.fill('#payments-0-amount', '450'); pg.fill('#payments-0-due', '2026-11-01')
    pg.click('[data-add="options"]'); pg.fill('#options-0-what', 'Add educational use'); pg.fill('#options-0-fee', '200'); pg.fill('#options-0-deadline', '2026-12-20')
    pg.fill('#f-doc', 'licenses/channel6.pdf')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    due = pg.inner_text('#due')
    check('Payment overdue since Nov 1, 2026: $450' in due and 'Exercise by Dec 20, 2026: Add educational use' in due, 'flags an overdue payment and an option to exercise soon')
    pg.click('[data-edit="contract-muddy-water-license"]'); pg.check('#payments-0-paid'); pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check('Nov 20' not in pg.inner_text('#due') and '$1,750 paid of $3,500' in pg.inner_text('[data-id="contract-muddy-water-license"]'), 'marks a payment paid')
    pg.click('[data-edit="contract-fieldtone-license"]'); pg.fill('#f-mfn', 'Opening scene music'); pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    pg.click('[data-edit="contract-muddy-water-license"]'); pg.fill('#f-mfn', 'opening scene music'); pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    ft = pg.inner_text('[data-id="contract-fieldtone-license"]')
    check('MFN with Muddy Water Hymn, sync and master: would rise to $3,500' in ft and 'MFN group: Opening scene music' in pg.inner_text('[data-id="contract-muddy-water-license"]'), 'flags a lower fee in a most-favored-nations group, and what it would rise to')
    check('Opening scene music' in pg.inner_text('#mfn') and '+$3,350' in pg.inner_text('#mfn'), 'sums what the group would cost more')
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    r = pg.inner_text('#report')
    check('License schedule' in r and 'Channel 6, 1993 flood report' in r and 'Add educational use' in r and 'Payments' in r, 'prints the license schedule')
    with pg.expect_download() as d:
        pg.click('#csvBtn')
    rows = list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
    check(rows[0][:3] == ['License', 'Kind', 'Licensor'] and len(rows) == 5, 'CSV lists every license')
    data = saved_project(pg, fake)
    lic = next(c for c in data['contracts'] if c.get('title') == 'Channel 6, 1993 flood report')
    el = next(e for e in data['thirdPartyElements'] if e['id'] == 'sample-08')
    mw = next(c for c in data['contracts'] if c['id'] == 'contract-muddy-water-license')
    a = next(x for x in data['assets'] if x['id'] in lic['assetIds'])
    check(lic['type'] == 'license' and lic['thirdPartyElementIds'] == ['sample-08'] and lic['payments'][0]['amount'] == 450 and lic['options'][0]['deadline'] == '2026-12-20' and lic['id'] in el['contractIds']
          and a['type'] == 'license' and a['relativePath'] == 'licenses/channel6.pdf', 'the license is saved and linked to its element')
    check(mw['payments'][0]['paid'] is True and mw['payments'][0]['paidDate'] == '2026-11-07', 'the payment is saved as paid')
    check(mw['mfnGroup'] == 'Opening scene music' and next(c for c in data['contracts'] if c['id'] == 'contract-fieldtone-license')['mfnGroup'] == 'Opening scene music', 'saves the group, matching its spelling')
    check([c for c in data['contracts'] if c.get('type') != 'license'] == [c for c in original['contracts'] if c.get('type') != 'license'], 'other contracts are unchanged')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

VTT_CLEAR = 'WEBVTT\n\n00:00:01.000 --> 00:00:05.000\nWe spoke with Ruth Hammond at the Hammond house.\n\n00:00:06.000 --> 00:00:10.000\nThen Muddy Water Hymn came on the radio.\n'

def test_clearance_report(browser, fake):
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'clearance-report', fake)
    pg.clock.set_fixed_time('2026-11-01T09:00:00')  # what counts as not cleared depends on today
    open_sample(pg, fake)
    check(pg.locator('#lines > li').count() == 6 and '7 marks · 4 not cleared' in pg.inner_text('#count') and pg.locator('#open li').count() == 4, 'shows the script, its marks and what is not cleared')
    check('Riverside Courier (defunct)' not in pg.inner_text('#open') and 'Leon Pryor: Release not signed yet' in pg.inner_text('#open'), 'reads clearances from the clearance log and releases')
    pg.click('#addBtn')
    pg.set_input_files('#f-file', files=[{'name': 'act-two.vtt', 'mimeType': 'text/vtt', 'buffer': VTT_CLEAR.encode()}]); pg.wait_for_timeout(200)
    check('2 lines read from act-two.vtt, with timecodes' in pg.inner_text('#parseNote'), 'reads a VTT script')
    mk = ctx.new_page(); mk.set_content('<p>[00:00:01] We spoke with Ruth Hammond.</p><p>[00:00:06] Then the radio came on.</p>'); pdf = mk.pdf(); mk.close()
    pg.set_input_files('#f-file', files=[{'name': 'act-two.pdf', 'mimeType': 'application/pdf', 'buffer': pdf}]); pg.wait_for_timeout(400)
    check('2 lines read from act-two.pdf, with timecodes' in pg.inner_text('#parseNote'), 'reads a script from a PDF')
    import zipfile
    docx = io.BytesIO()
    with zipfile.ZipFile(docx, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('word/document.xml', '<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>[00:00:01] We spoke with Ruth Hammond.</w:t></w:r></w:p></w:body></w:document>')
    pg.set_input_files('#f-file', files=[{'name': 'act-two.docx', 'mimeType': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document', 'buffer': docx.getvalue()}]); pg.wait_for_timeout(400)
    check('1 line read from act-two.docx, with timecodes' in pg.inner_text('#parseNote'), 'reads a script from a Word document')
    pg.set_input_files('#f-file', files=[{'name': 'broken.pdf', 'mimeType': 'application/pdf', 'buffer': b'not a pdf'}]); pg.wait_for_timeout(300)
    check("broken.pdf isn't a PDF" in pg.inner_text('#toast'), "says when a file can't be read")
    pg.set_input_files('#f-file', files=[{'name': 'act-two.vtt', 'mimeType': 'text/vtt', 'buffer': VTT_CLEAR.encode()}]); pg.wait_for_timeout(200)
    pg.fill('#f-start', '01:10:00:00')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check(pg.locator('#lines > li').count() == 2 and pg.locator('#lines > li').first.inner_text().startswith('01:10:01:00'), 'shows program timecode for each line')
    pg.click('#findBtn'); pg.wait_for_timeout(200)
    check(pg.locator('#lines .chip').count() == 3, 'finds the names of people, places and music from the project')
    pg.locator('#lines [data-mark]').nth(1).click()
    pg.fill('#m-words', 'television'); pg.select_option('#m-kind', 'product')
    pg.click('#markForm button[type="submit"]')
    check(pg.is_visible('#markDialog'), 'refuses words that are not in the line')
    pg.fill('#m-words', 'the radio'); pg.select_option('#m-override', 'cleared'); pg.fill('#m-note', 'A generic radio, no brand visible')
    check('Cleared: A generic radio' in pg.inner_text('#markStatus'), 'shows the clearance as you mark')
    pg.click('#markForm button[type="submit"]'); pg.wait_for_timeout(200)
    check(pg.locator('#lines .chip').count() == 4 and pg.locator('#open li').count() == 2 and 'Ruth Hammond' not in pg.inner_text('#open'), 'a signed release clears a person; a pending one does not')
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    r = pg.inner_text('#report')
    check('Annotated script: clearance report' in r and '[1] Person: Ruth Hammond: Release signed' in r and 'NOT CLEARED' in r and 'Not cleared yet' in r and '01:10:06:00' in r, 'prints the report')
    with pg.expect_download() as d:
        pg.click('#csvBtn')
    rows = list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
    check(rows[0][:4] == ['Timecode', 'Speaker', 'Line', 'Marked words'] and len(rows) == 5, 'CSV has a row for each mark')
    pg.locator('#lines [data-mark]').first.click()
    pg.fill('#m-words', 'house. Then'); pg.select_option('#m-kind', 'other')
    pg.click('#markForm button[type="submit"]')
    check(pg.is_visible('#markDialog'), 'refuses words from two lines unless the box is ticked')
    pg.check('#m-next'); pg.click('#m-addEl'); pg.wait_for_timeout(100)
    check(pg.is_visible('#m-addHint') and pg.input_value('#m-element') != '' and pg.is_hidden('#m-addEl'), 'adds the marked words to the clearance log')
    pg.click('#markForm button[type="submit"]'); pg.wait_for_timeout(200)
    check(pg.locator('#lines > li').nth(1).locator('mark.m', has_text='Then').count() == 1, 'highlights the words that run on into the next line')
    data = saved_project(pg, fake)
    sc = data['clearanceReport']['scripts']
    new = next(x for x in sc if x['name'] == 'act-two')
    ruth = next(m for m in new['marks'] if m['words'] == 'Ruth Hammond')
    radio = next(m for m in new['marks'] if m['words'] == 'the radio')
    span = next(m for m in new['marks'] if m['words'] == 'house. Then')
    el = next(e for e in data['thirdPartyElements'] if e['id'] == span.get('elementId'))
    check(span['endSegId'] == new['segments'][1]['id'] and el['description'] == 'house. Then' and el['type'] == 'Other' and el['status'] == 'not-started' and el['tcIn'] == '01:10:01:00', 'saves the mark across two lines and the new clearance log element')
    check(new['startTc'] == '01:10:00:00' and len(new['marks']) == 5 and ruth['personId'] == 'person-ruth-hammond' and ruth['auto'] is True and radio['override'] == 'cleared' and radio['kind'] == 'product', 'the script and marks are saved')
    check(sc[0] == original['clearanceReport']['scripts'][0] and data['contracts'] == original['contracts'], 'other data is unchanged')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_chain_of_title(browser, fake):
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'chain-of-title', fake)
    open_sample(pg, fake)
    miss = pg.inner_text('#missing')
    check('Composer agreement' in miss and 'Appearance release: Daniel Okafor' in miss and 'Fair use opinion letter' in miss and 'Muddy Water Hymn' in miss, 'flags what is missing, from the project and the checklist')
    check('In hand' in pg.inner_text('[data-key="ot-eo"]') and 'legal/eo-certificate-2026.pdf' in pg.inner_text('[data-key="ot-eo"]') and 'Not needed' in pg.inner_text('[data-key="ul-option"]'), 'shows linked documents and items not needed')
    check('2 of 3 deal memos not signed' in pg.inner_text('[data-key="ag-crew"]'), 'works out the crew deal memos from the project')
    before = pg.inner_text('#count')
    pg.click('[data-edit="contract:contract-pryor-appearance"]')
    check('Missing, from the project: Not signed yet' in pg.inner_text('#autoNote'), 'explains a status from the project')
    pg.click('#editorCancel')
    pg.click('[data-edit="cr-film"]'); pg.select_option('#f-status', ''); pg.fill('#f-path', 'legal/copyright-certificate.pdf'); pg.fill('#f-note', 'Registered Nov 2026')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check('In hand' in pg.inner_text('[data-key="cr-film"]'), 'linking a document puts an item in hand')
    pg.click('[data-edit="ag-finance"]'); pg.select_option('#f-status', 'na'); pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    pg.click('#addBtn'); pg.fill('#f-title', 'Distribution agreement'); pg.select_option('#f-section', 'agreements'); pg.fill('#f-path', 'legal/distribution.pdf')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check(pg.locator('[data-key] .nm:has-text("Distribution agreement")').count() == 1 and pg.inner_text('#count') != before, 'adds your own item')
    pg.click('[data-edit="ag-director"]'); pg.fill('#f-path', 'legal/director-agreement.pdf'); pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    pg.click('#schedBtn'); pg.fill('#oftSchedName', 'Northbound Pictures')
    pg.fill('#oftSchedText', 'CHAIN OF TITLE:\n1. Distribution agreement\n2. Lab access letter\n- Composer\'s certificate of authorship\n')
    check('2 documents to add, 1 already on the list' in pg.inner_text('#oftSchedNote'), "reads a pasted delivery schedule, leaving out headings and what's already there")
    pg.click('#oftSchedAdd'); pg.wait_for_timeout(200)
    lab = pg.locator('[data-key]').filter(has=pg.locator('.nm', has_text='Lab access letter'))
    check(lab.count() == 1 and "On Northbound Pictures's schedule" in lab.inner_text() and pg.locator('#sections h3:has-text("Insurance and other") + ol [data-key] .nm:has-text("Lab access letter")').count() == 1, "adds the schedule's documents in a likely section")
    with pg.expect_download() as d:
        pg.click('#listSaveBtn')
    shared = json.loads(open(d.value.path(), encoding='utf-8').read())
    check(shared['kind'] == 'chain-of-title-schedule' and any(i.get('schedule') == 'Northbound Pictures' for i in shared['items']), 'saves your documents as a list')
    folder = root / 'tests' / '.tmp-binder' / 'river'
    (folder / 'legal').mkdir(parents=True, exist_ok=True)
    mk = ctx.new_page()
    for name, html in [('director-agreement.pdf', '<p>The director agrees the film is a work made for hire for the production.</p>'), ('distribution.pdf', '<p>Distribution terms.</p><p style="page-break-before: always">Page two.</p>'), ('eo-certificate-2026.pdf', '<p>Certificate of insurance.</p>'), ('copyright-certificate.pdf', '<p>Certificate of registration.</p>')]:
        mk.set_content(html); (folder / 'legal' / name).write_bytes(mk.pdf())
    mk.close()
    pg.click('#docsBtn'); pg.set_input_files('#docsFolder', str(folder)); pg.wait_for_timeout(200)
    check('4 files in the folder you chose' in pg.inner_text('#docsFolderNote'), 'reads the folder of documents')
    pg.click('#checkBtn'); pg.wait_for_timeout(800)
    res = pg.inner_text('#docsResult')
    check('Has work for hire language' in res and 'No work-for-hire or assignment language found' in res, 'checks agreements for work-for-hire or assignment language')
    with pg.expect_download() as d:
        pg.click('#mergeBtn')
    merged = open(d.value.path(), 'rb').read()
    check(merged.startswith(b'%PDF') and merged.count(b'/Type /Page') - merged.count(b'/Type /Pages') >= 5 and 'in tab order' in pg.inner_text('#docsResult'), 'joins the documents in hand into one PDF %s' % pg.inner_text('#docsResult'))
    pg.click('#docsClose')
    import shutil; shutil.rmtree(folder.parent)
    check('Has work for hire language (river/legal/director-agreement.pdf)' in pg.inner_text('[data-key="ag-director"]'), 'shows what the check found on each agreement')
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    r = pg.inner_text('#report')
    check('Chain of title' in r and 'Tab' in r and 'MISSING' in r and 'Distribution agreement' in r and 'legal/copyright-certificate.pdf' in r and 'Co-production' not in r, 'prints the index and cover sheets, without items not needed')
    with pg.expect_download() as d:
        pg.click('#csvBtn')
    rows = list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
    check(rows[0][:4] == ['Tab', 'Section', 'Document', 'Status'] and len(rows) == pg.locator('#sections .row').count() + 1, 'CSV lists every item')
    check(rows[0][-2:] == ["Distributor's schedule", 'Agreement language'] and any(r[-2] == 'Northbound Pictures' for r in rows), 'CSV has the schedule and the language check')
    data = saved_project(pg, fake)
    it = {x['key']: x for x in data['chainOfTitle']['items']}
    a = next(x for x in data['assets'] if x['id'] == it['cr-film']['assetIds'][0])
    custom = next(x for x in data['chainOfTitle']['items'] if x.get('custom'))
    dr = it['ag-director']
    check(dr['languageCheck']['found'] == ['work for hire'] and dr['languageCheck']['file'] == 'river/legal/director-agreement.pdf' and next(x for x in data['chainOfTitle']['items'] if x.get('title') == 'Lab access letter')['schedule'] == 'Northbound Pictures', 'saves the schedule items and the language check')
    check(a['type'] == 'chain of title document' and a['relativePath'] == 'legal/copyright-certificate.pdf' and 'status' not in it['cr-film'] and it['ag-finance']['status'] == 'na' and custom['title'] == 'Distribution agreement' and custom['section'] == 'agreements', 'the binder is saved')
    check(data['contracts'] == original['contracts'] and data['people'] == original['people'], 'other data is unchanged')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_deal_memo_timecards(browser, fake):
    # Union rates, overtime, meal penalties, turnaround and timecards, from the daily reports' times.
    d = json.loads(sample)
    d['dailyReports'] = [
        {'id': 'dr-a', 'shootDayId': 'shootday-may-1', 'callTime': '07:00', 'lunchStart': '13:30', 'lunchEnd': '14:00', 'wrapTime': '21:00',
         'crew': [{'id': 'c1', 'personId': 'person-teo-ramirez', 'role': 'Director of photography', 'call': '07:00', 'wrap': '21:00', 'mealMinutes': 30},
                  {'id': 'c2', 'personId': 'person-lena-ward', 'role': 'Director', 'mealMinutes': 30}]},
        {'id': 'dr-b', 'shootDayId': 'shootday-may-2', 'callTime': '06:00', 'lunchStart': '12:00', 'lunchEnd': '12:30', 'wrapTime': '16:00',
         'crew': [{'id': 'c3', 'personId': 'person-teo-ramirez', 'role': 'Director of photography', 'mealMinutes': 30},
                  {'id': 'c4', 'personId': 'person-priya-nair', 'role': 'Editor', 'call': '09:00', 'wrap': '17:00', 'mealMinutes': 30}]}]
    ctx, pg, errs = new_page(browser, 'deal-memos', fake)
    if fake:
        pg.evaluate('t => window.__file.text = t', json.dumps(d)); pg.click('#openBtn')
    else:
        pg.set_input_files('#fileInput', files=[{'name': 'p.oft.json', 'mimeType': 'application/json', 'buffer': json.dumps(d).encode()}])
    pg.wait_for_function("document.getElementById('filmMeta').textContent.trim() !== ''")
    check('1 week of daily reports' in pg.inner_text('#payState'), 'counts the weeks of daily reports (%s)' % pg.inner_text('#payState'))

    pg.click('#ratesBtn')
    check(pg.input_value('#r-dayHours') == '10' and pg.input_value('#r-turnaroundHours') == '10', 'rules start from the usual defaults')
    pg.fill('#r-mealPenalty', '25')
    pg.click('#urAddBtn')
    pg.fill('#urRows .ur-row:last-child .u-role', 'Director of photography'); pg.fill('#urRows .ur-row:last-child .u-min', '800')
    pg.set_input_files('#urInput', files=[{'name': 'rates.csv', 'mimeType': 'text/csv', 'buffer': b'Role,Agreement,Minimum,Per\nEditor,Editors Guild,2500,Week\nDirector of photography,Local 600,900,day\n'}])
    pg.wait_for_timeout(200)
    check(pg.locator('#urRows .ur-row').count() == 2 and pg.input_value('#urRows .ur-row:first-child .u-min') == '900', 'loads rates from a file, replacing a role already listed')
    with pg.expect_download() as dl:
        pg.click('#urCsvBtn')
    rr = list(csv.reader(io.StringIO(open(dl.value.path(), encoding='utf-8-sig').read())))
    check(rr[0] == ['Role', 'Agreement', 'Minimum', 'Per'] and ['Editor', 'Editors Guild', '2500', 'Week'] in rr, 'exports the rates in the same columns (%s)' % rr)
    pg.click('#ratesForm button[type="submit"]'); pg.wait_for_timeout(200)
    check('Below the Local 600 minimum of $900 a day' in pg.inner_text('[data-id="contract-deal-teo"]') and 'Below the Editors Guild minimum' in pg.inner_text('[data-id="contract-deal-priya"]'),
          'flags deal memos below the minimum for their role')
    pg.click('[data-edit="contract-deal-teo"]')
    check(pg.is_visible('#minNote') and 'This rate is below it' in pg.inner_text('#minNote'), 'the memo shows the minimum and warns')
    pg.fill('#f-rate', '950'); pg.locator('#f-rate').dispatch_event('input')
    check('below' not in pg.inner_text('#minNote') and 'Local 600 minimum for Director of photography: $900 a day' in pg.inner_text('#minNote'), 'a rate above the minimum just shows it')
    pg.click('#editorCancel')

    pg.click('#timecardsBtn')
    check(pg.is_visible('#tcNotPayroll') and "doesn't replace a payroll service" in pg.inner_text('#tcNotPayroll'), 'says plainly it is not a payroll service')
    teo = pg.inner_text('#tcList [data-person="person-teo-ramirez"]')
    check('13.5' in teo and 'Total $2,137.50' in teo and 'meal penalties $75.00' in teo and 'short turnaround $112.50' in teo, 'works out overtime, double time, meal penalties and a short turnaround (%s)' % teo)
    check('No deal memo with a rate' in pg.inner_text('#tcList [data-person="person-lena-ward"]') and 'Total $2,200.00' in pg.inner_text('#tcList [data-person="person-priya-nair"]'),
          'a weekly rate counts once, and someone without a memo gets hours only')
    with pg.expect_download() as dl:
        pg.click('#tcCsvBtn')
    rows = list(csv.DictReader(io.StringIO(open(dl.value.path(), encoding='utf-8-sig').read())))
    t = next(r for r in rows if r['Name'] == 'Teo Ramirez')
    check(len(rows) == 3 and t['Week starting'] == '2026-05-11' and t['Overtime hours'] == '2' and t['Double-time hours'] == '1.5' and t['Meal penalties'] == '3' and t['Rest short (hours)'] == '1' and t['Total'] == '2137.5',
          'the payroll summary has a row for each person (%s)' % t)
    pg.click('#tcPrintBtn'); pg.wait_for_timeout(200)
    r = pg.inner_text('#report')
    check(r.startswith('Timecards, week of') and 'Approved for the production' in r and "isn't a payroll service" in r, 'prints the timecards to sign')
    pg.click('#tcClose')
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    check(pg.inner_text('#report').startswith('Not legal advice'), 'printing a memo afterwards prints the memo')

    pg.click('#addBtn')
    pg.select_option('#f-kind', 'cast')
    check(pg.inner_text('#f-personLabel') == 'Cast member', 'a cast memo asks for the cast member')
    pg.select_option('#f-person', '__new'); pg.fill('#f-pname', 'Sam Lee'); pg.fill('#f-role', 'Narrator'); pg.fill('#f-rate', '400')
    pg.click('#editorSubmit'); pg.wait_for_timeout(300)
    sam = pg.locator('#rows .row:has-text("Sam Lee")')
    check('Cast' in sam.inner_text(), 'cast memos are marked in the list')
    pg.select_option('#printSel', sam.get_attribute('data-id'))
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    r = pg.inner_text('#report')
    check('Cast deal memo' in r and 'Cast member: Sam Lee' in r, 'prints a cast deal memo')
    data = saved_project(pg, fake)
    p = data['payroll']
    check(p['rules'] == {'mealPenalty': 25} and len(p['rates']) == 2 and next(x for x in p['rates'] if x['role'] == 'Director of photography')['minimum'] == 900,
          'saves only the changed rules, and the rates (%s)' % p)
    m = next(c for c in data['contracts'] if c.get('type') == 'deal memo' and c.get('role') == 'Narrator')
    s = next(x for x in data['people'] if x['name'] == 'Sam Lee')
    check(m['dealKind'] == 'cast' and s.get('onCamera') is True and 'dealKind' not in next(c for c in data['contracts'] if c['id'] == 'contract-deal-teo'), 'saves the kind of memo, and new cast are on camera')
    check(data['dailyReports'] == d['dailyReports'], 'the daily reports are unchanged')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()


def test_deal_memos(browser, fake):
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'deal-memos', fake)
    open_sample(pg, fake)
    check(pg.locator('#rows .row').count() == 3 and 'In the budget' in pg.inner_text('[data-id="contract-deal-teo"]') and 'Not in the budget yet' in pg.inner_text('[data-id="contract-deal-priya"]'),
          'lists deal memos with their place in the budget')
    check('Priya Nair' in pg.inner_text('#waiting') and 'Lena Ward' in pg.inner_text('#crew'), 'lists memos waiting for a signature, and crew without one')

    pg.click('[data-for="person-lena-ward"]')
    check(pg.input_value('#f-role') == 'Director' and pg.is_visible('#calNote') and '4 days' in pg.inner_text('#calText'), 'fills in the role, and finds their days in the shooting calendar')
    pg.click('#calBtn')
    pg.fill('#f-rate', '900'); pg.locator('#f-rate').dispatch_event('input')
    check(pg.input_value('#f-start') == '2026-05-12' and pg.input_value('#f-guarantee') == '4' and pg.input_value('#f-total') == '$3,600', 'uses the calendar dates and works out the total')
    pg.fill('#f-credit', 'Directed by Lena Ward')
    pg.select_option('#f-account', 'account-1300'); pg.select_option('#f-fringe', 'fringe-payroll'); pg.select_option('#f-status', 'sent')
    pg.click('#editorSubmit'); pg.wait_for_timeout(300)
    check('In the budget' in pg.inner_text('#rows .row:has-text("Lena Ward")'), 'sends the rate to the budget')

    pg.click('[data-edit="contract-deal-teo"]')
    pg.fill('#f-rate', '800')
    pg.click('#editorSubmit'); pg.wait_for_timeout(300)
    pg.click('#addBtn')
    pg.select_option('#f-person', '__new'); pg.fill('#f-pname', 'Jo Park'); pg.fill('#f-role', 'Sound recordist'); pg.fill('#f-rate', '550')
    pg.click('#editorSubmit'); pg.wait_for_timeout(300)
    pg.click('[data-edit="contract-deal-priya"]')
    pg.set_input_files('#scanInput', files=[{'name': 'priya signed.pdf', 'mimeType': 'application/pdf', 'buffer': b'%PDF-1.4 sample'}])
    check(pg.input_value('#f-status') == 'signed', 'attaching a signed copy marks the memo signed')
    pg.click('#editorSubmit'); pg.wait_for_timeout(300)

    pg.select_option('#printSel', 'contract-deal-teo')
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    r = pg.inner_text('#report')
    check(r.startswith('Not legal advice') and 'written for California, USA' in r and '$800 a day' in r and 'Crew member' in r, 'prints the memo to sign, with the notice first')
    with pg.expect_download() as d:
        pg.click('#csvBtn')
    rows = list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
    check(rows[0][:3] == ['Name', 'Role', 'Status'] and len(rows) == 6, 'CSV lists every deal memo')
    data = saved_project(pg, fake)
    memos = {c['id']: c for c in data['contracts'] if c.get('type') == 'deal memo'}
    lines = {l['id']: l for l in data['budget']['lines']}
    lena = next(c for c in memos.values() if c['personIds'] == ['person-lena-ward'])
    ll = lines[lena['budgetLineIds'][0]]
    check(ll['accountId'] == 'account-1300' and ll['quantity'] == 4 and ll['rate'] == 900 and ll['unit'] == 'Days' and ll['fringeId'] == 'fringe-payroll' and lena['status'] == 'sent' and lena['sentDate'],
          'the new memo and its budget line are saved')
    check(lines['line-2000-5']['rate'] == 800 and lines['line-2000-5']['description'] == 'Cinematographer' and lines['line-2100-7']['accountId'] == 'account-2100',
          'an existing budget line takes the new rate and keeps its account and name')
    jo = next(p for p in data['people'] if p['name'] == 'Jo Park')
    priya = memos['contract-deal-priya']
    scan = next(a for a in data['assets'] if a['id'] == priya['assetIds'][0])
    check(jo['roles'] == ['Sound recordist'] and priya['status'] == 'signed' and scan['type'] == 'signed deal memo' and scan['relativePath'] == 'deal-memos/priya signed.pdf',
          'a new person joins the project, and the signed copy is recorded')
    check(data['locations'] == original['locations'] and [c for c in data['contracts'] if c.get('type') != 'deal memo'] == [c for c in original['contracts'] if c.get('type') != 'deal memo'],
          "other contracts and data are unchanged")
    check(not errs, 'no page errors %s' % errs)
    ctx.close()
    # The credits builder checks the credit a deal memo requires.
    ctx, pg, errs = new_page(browser, 'credits-builder', False)
    pg.set_input_files('#fileInput', files=[{'name': 'p.oft.json', 'mimeType': 'application/json', 'buffer': json.dumps(data).encode()}])
    pg.wait_for_function("document.getElementById('filmMeta').textContent.trim() !== ''")
    check('Directed by Lena Ward' in pg.inner_text('body'), "the credits builder lists a deal memo's required credit")
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_daily_report(browser, fake):
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'daily-production-report', fake, fixed_today('2026-11-01'))
    pg.on('dialog', lambda d: d.accept())
    open_sample(pg, fake)
    check(pg.locator('#rows .row').count() == 1 and '23.5 h total' in pg.inner_text('#rows') and '20 min lost' in pg.inner_text('#rows') and pg.inner_text('#missCount') == '1' and 'May 13' in pg.inner_text('#missing'),
          'lists reports with total hours and minutes lost, and shoot days with none')
    pg.click('#missing [data-day="shootday-may-2"]')
    check(pg.input_value('#f-day') == 'shootday-may-2' and pg.input_value('#f-call') == '' and pg.input_value('#f-wrap') == '' and pg.locator('#crew .item').count() == 0 and 'No call sheet' in pg.inner_text('#sheetNote'),
          'a day with no call sheet starts blank')
    pg.fill('#f-call', '07:30'); pg.fill('#f-wrap', '18:00'); pg.fill('#f-lunch1', '12:30'); pg.fill('#f-lunch2', '13:00')
    pg.click('[data-add="crew"]')
    check(pg.input_value('#crew-0-call') == '07:30' and pg.input_value('#crew-0-wrap') == '18:00' and pg.input_value('#crew-0-mealMinutes') == '30', 'a new person starts with the day\'s call, wrap and lunch')
    pg.select_option('#crew-0-personId', 'person-lena-ward'); pg.fill('#crew-0-role', 'Camera')
    pg.click('[data-add="crew"]')
    pg.fill('#crew-1-name', '=Temp sound'); pg.fill('#crew-1-call', '22:00'); pg.fill('#crew-1-wrap', '02:00'); pg.fill('#crew-1-mealMinutes', '0')
    check('Lena Ward' in pg.inner_text('#crew') and 'wraps next day' in pg.inner_text('#crew') and pg.inner_text('#totals') == 'Total hours: 14 · Minutes lost: 0', 'hours are worked out, less the meal break, and a wrap past midnight counts as the next day')
    pg.fill('#f-shot', 'Pickup shots at the diner')
    pg.click('[data-add="incidents"]'); pg.select_option('#incidents-0-kind', 'equipment'); pg.fill('#incidents-0-time', '10:15'); pg.fill('#incidents-0-minutesLost', '15'); pg.fill('#incidents-0-text', 'Battery failed on the A camera')
    check(pg.inner_text('#totals') == 'Total hours: 14 · Minutes lost: 15', 'minutes lost are totalled')
    pg.fill('#f-call', '25:00'); pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check(pg.is_visible('#editor') and pg.locator('#editor').evaluate('d => d.open'), 'a badly formed time is refused')
    pg.fill('#f-call', '7:30'); pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check(not pg.is_visible('#editor') and pg.locator('#rows .row').count() == 2 and 'Every shoot day so far has a report' in pg.inner_text('#missing'), 'saving the report adds it and clears the shoot day from the list')
    pg.click('[data-edit="dailyreport-may-1"]')
    check(pg.input_value('#f-call') == '07:00' and pg.locator('#crew .item').count() == 3 and pg.locator('#cards input:checked').count() == 2 and pg.inner_text('#totals') == 'Total hours: 23.5 · Minutes lost: 20',
          'opens the existing report with its crew, cards and totals')
    pg.click('[data-add="incidents"]'); pg.fill('#incidents-1-minutesLost', '10'); pg.fill('#incidents-1-text', 'Generator trouble')
    pg.fill('#crew-2-wrap', '13:00')
    check(pg.inner_text('#totals') == 'Total hours: 24.5 · Minutes lost: 30', 'editing a wrap time and adding an incident updates the totals')
    pg.fill('#f-prepared', 'Ana Reyes'); pg.fill('#f-approved', 'Lena Ward')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    pg.select_option('#printSel', 'dailyreport-may-1')
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    r = pg.inner_text('#report')
    check('Daily production report' in r and 'Daniel Okafor' in r and 'Interview subject' in r and '24.5' in r and 'Wind gusts' in r and 'Generator trouble' in r and 'Camera' in r and 'A001' in r and 'S001' in r and 'Battery failed' not in r,
          "prints the chosen day's report with crew, cards and incidents")
    check('Prepared by: Ana Reyes' in r and 'Approved by: Lena Ward' in r and pg.locator('#report .r-sign .r-line').count() == 4, 'the printed report has signature lines with names and dates')
    with pg.expect_download() as d:
        pg.click('#csvBtn')
    rows = list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
    by = {x[2]: x for x in rows[1:]}
    check(rows[0][:3] == ['Date', 'Shoot day', 'Name'] and len(rows) == 6 and by['Ana Reyes'][7] == '9.75' and by['Daniel Okafor'][7] == '5' and by["'=Temp sound"][7] == '4' and by['Lena Ward'][4] in ('07:00', '07:30'),
          'CSV has crew hours, one row for each person each day, with a guard against formulas')
    data = saved_project(pg, fake)
    rs = {x['id']: x for x in data['dailyReports']}
    new = next(x for x in data['dailyReports'] if x['shootDayId'] == 'shootday-may-2')
    may1 = rs['dailyreport-may-1']
    check(new['callTime'] == '07:30' and new['wrapTime'] == '18:00' and new['lunchStart'] == '12:30' and new['shot'] == 'Pickup shots at the diner' and 'callSheetId' not in new and 'mediaReportIds' not in new
          and new['crew'][0]['personId'] == 'person-lena-ward' and new['crew'][1]['name'] == '=Temp sound' and new['crew'][1]['wrap'] == '02:00' and new['incidents'][0]['kind'] == 'equipment' and new['incidents'][0]['minutesLost'] == 15,
          'the new report is saved')
    check(may1['callSheetId'] == 'callsheet-day-1' and may1['mediaReportIds'] == ['report-a001', 'report-s001'] and len(may1['incidents']) == 2 and may1['crew'][2]['wrap'] == '13:00' and may1['crew'][2]['note'] == 'Morning only' and may1['notes'] == 'Fictional sample report.' and may1['preparedBy'] == 'Ana Reyes' and may1['approvedBy'] == 'Lena Ward'
          and 'hours' not in json.dumps(data['dailyReports']).lower(), 'the edited report keeps its other fields and never stores hours')
    check(data['callSheets'] == original['callSheets'] and data['mediaReports'] == original['mediaReports'] and data['people'] == original['people'] and data['shootDays'] == original['shootDays'], 'other data is unchanged')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

    ctx, pg, errs = new_page(browser, 'daily-production-report', fake, fixed_today('2026-11-01'))
    pg.on('dialog', lambda d: d.accept())
    open_sample(pg, fake)
    pg.click('[data-edit="dailyreport-may-1"]'); pg.click('#deleteBtn'); pg.wait_for_timeout(200)
    check(pg.locator('#rows .row').count() == 0 and pg.inner_text('#missCount') == '2' and 'starts from the call sheet' in pg.inner_text('#missing'), 'removing a report puts its day back in the list, which says it starts from the call sheet')
    pg.click('#missing [data-day="shootday-may-1"]')
    check(pg.input_value('#f-call') == '07:00' and pg.input_value('#f-wrap') == '17:00' and pg.input_value('#f-lunch1') == '12:00' and pg.input_value('#f-lunch2') == '13:00' and 'Day 1 of 2' in pg.inner_text('#sheetNote'),
          "a new report starts from the day's call sheet: call, wrap and lunch")
    check(pg.locator('#crew .item').count() == 2 and pg.input_value('#crew-0-personId') == 'person-ana-reyes' and pg.input_value('#crew-0-role') == 'Producer' and pg.input_value('#crew-1-call') == '08:00' and pg.input_value('#crew-0-mealMinutes') == '60'
          and pg.locator('#cards input:checked').count() == 2, 'the call sheet crew and the day\'s cards come across')
    pg.select_option('#f-day', 'shootday-may-2')
    check(pg.input_value('#f-call') == '' and pg.locator('#crew .item').count() == 0, 'choosing another day starts over while nothing is typed')
    pg.select_option('#f-day', 'shootday-may-1')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    data = saved_project(pg, fake)
    r = data['dailyReports'][0]
    check(len(data['dailyReports']) == 1 and r['shootDayId'] == 'shootday-may-1' and r['callSheetId'] == 'callsheet-day-1' and r['callTime'] == '07:00' and r['lunchEnd'] == '13:00' and [c['personId'] for c in r['crew']] == ['person-ana-reyes', 'person-daniel-okafor']
          and r['mediaReportIds'] == ['report-a001', 'report-s001'] and data['callSheets'] == original['callSheets'], 'the report started from the call sheet is saved and the call sheet is unchanged')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_expense_statements(browser, fake):
    # Bank and card statements: OFX, a bank CSV with debit and credit columns, and a card CSV with charges as positive numbers.
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'expense-log', fake)
    open_sample(pg, fake)
    ofx = ('OFXHEADER:100\nDATA:OFXSGML\n\n<OFX><CREDITCARDMSGSRSV1><CCSTMTTRNRS><CCSTMTRS><CURDEF>USD<CCACCTFROM><ACCTID>0000</CCACCTFROM><BANKTRANLIST>\n'
           '<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20260511120000[-5:EST]<TRNAMT>-62.40<FITID>t1<NAME>ROADSIDE FUEL</STMTTRN>\n'
           '<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20260512<TRNAMT>-120.00<FITID>t2<NAME>LUMBER YARD<MEMO>Set build</STMTTRN>\n'
           '<STMTTRN><TRNTYPE>CREDIT<DTPOSTED>20260513<TRNAMT>30.00<FITID>t3<NAME>REFUND</STMTTRN>\n</BANKTRANLIST></CCSTMTRS></CCSTMTTRNRS></CREDITCARDMSGSRSV1></OFX>\n')
    def load(name, text):
        pg.set_input_files('#stmtInput', files=[{'name': name, 'mimeType': 'application/octet-stream', 'buffer': text.encode()}])
        pg.wait_for_selector('#stmtDialog[open]')
    pg.click('#stmtBtn')
    load('card.qfx', ofx)
    rows = pg.locator('#stmtRows tr')
    check(pg.inner_text('#stmtSummary') == '3 transactions: 2 money out, 1 money in. 1 looks like one already in the log.', 'reads an OFX statement (%s)' % pg.inner_text('#stmtSummary'))
    check(not rows.nth(0).locator('input').is_checked() and rows.nth(1).locator('input').is_checked() and rows.nth(2).locator('input').is_disabled() and 'Money in' in rows.nth(2).inner_text(),
          'one already in the log starts unticked, and money in can\'t be added')
    check(pg.input_value('#stmtMethod') == 'card' and pg.is_hidden('#stmtFlipBox'), 'a card statement is paid by card')
    pg.click('#stmtAdd')
    check(pg.is_visible('#stmtDialog'), 'asks for a budget account before adding')
    pg.select_option('#stmtAccount', 'account-2200')
    check(pg.inner_text('#stmtAdd') == 'Add 1 expense', 'the button says how many it adds')
    pg.click('#stmtAdd'); pg.wait_for_timeout(200)
    check(pg.locator('#rows tr').count() == len(original['expenses']) + 1, 'adds the picked transaction')

    pg.click('#stmtBtn')
    load('bank.csv', 'Account,Production checking\n\nDate,Description,Debit,Credit,Balance\n05/14/2026,Hardware store,45.10,,954.90\n05/15/2026,Deposit,,500.00,1454.90\n')
    check(pg.inner_text('#stmtSummary') == '2 transactions: 1 money out, 1 money in.' and '$45.10' in rows.nth(0).inner_text(), 'reads a bank CSV with debit and credit columns, below the account details')
    rows.nth(0).locator('select').select_option('account-2200')
    pg.click('#stmtAdd'); pg.wait_for_timeout(200)

    pg.click('#stmtBtn')
    load('card.csv', 'Transaction Date,Description,Amount\n2026-05-16,Coffee for crew,18.50\n2026-05-17,Payment thank you,-200.00\n2026-05-18,Tape and batteries,32.00\n')
    check(pg.is_visible('#stmtFlipBox') and pg.is_checked('#stmtFlip') and rows.nth(0).locator('input').is_checked() and rows.nth(1).locator('input').is_disabled(),
          'works out that a card CSV lists charges as positive numbers')
    pg.uncheck('#stmtFlip')
    check(rows.nth(0).locator('input').is_disabled() and '$200.00' in rows.nth(1).inner_text(), 'the sign can be switched')
    pg.check('#stmtFlip')
    rows.nth(2).locator('input').uncheck()
    pg.select_option('#stmtAccount', 'account-2200')
    pg.click('#stmtAdd'); pg.wait_for_timeout(200)

    pg.click('#stmtBtn')
    load('card.qfx', ofx)
    check('2 look like ones already in the log' in pg.inner_text('#stmtSummary') and pg.is_disabled('#stmtAdd'), 'importing the same statement again adds nothing (%s)' % pg.inner_text('#stmtSummary'))
    pg.click('#stmtCancel')
    data = saved_project(pg, fake)
    new = [e for e in data['expenses'] if e['id'] not in {x['id'] for x in original['expenses']}]
    lumber = next(e for e in new if e.get('bankRef') == 't2')
    check(len(new) == 3 and lumber['amount'] == 120 and lumber['payee'] == 'LUMBER YARD' and lumber['description'] == 'Set build' and lumber['method'] == 'card' and lumber['accountId'] == 'account-2200'
          and sorted(e['amount'] for e in new) == [18.5, 45.1, 120], 'saves the new expenses (%s)' % new)
    check(not errs, 'no page errors %s' % errs)
    ctx.close()


def test_expense_log(browser, fake):
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'expense-log', fake, fixed_today('2026-11-01'))
    open_sample(pg, fake)
    n0 = len(original['expenses']); t0 = sum(e['amount'] for e in original['expenses'])
    check(pg.locator('#rows tr').count() == n0 and '${:,.2f}'.format(t0) in pg.inner_text('#grandTotal'), 'lists expenses and the grand total')
    pg.select_option('#kindFilter', 'perdiem')
    check(pg.locator('#rows tr').count() == 1, 'filters by type')
    pg.select_option('#kindFilter', '')
    pg.fill('#search', 'diner'); check(pg.locator('#rows tr').count() == 1, 'searches expenses'); pg.fill('#search', '')
    pg.click('#addBtn')
    pg.fill('#f-date', '2026-05-13'); pg.fill('#f-amount', '12.50'); pg.select_option('#f-account', 'account-2400')
    pg.fill('#f-description', 'Batteries'); pg.fill('#f-payee', 'Corner Shop (fictional)')
    pg.set_input_files('#f-receipt', {'name': 'Batteries Receipt.jpg', 'mimeType': 'image/jpeg', 'buffer': b'fake'})
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check(not pg.is_visible('#editor') and pg.locator('#rows tr').count() == n0 + 1 and 'Batteries Receipt.jpg' in pg.inner_text('#rows'), 'adds an expense with a receipt name')
    pg.click('#addBtn'); pg.select_option('#f-kind', 'perdiem'); pg.fill('#f-amount', '45'); pg.select_option('#f-account', 'account-2400')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check(pg.is_visible('#editor'), 'a per diem needs a person')
    pg.select_option('#f-person', 'person-daniel-okafor'); pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check(pg.locator('#rows tr').count() == n0 + 2 and '${:,.2f}'.format(t0 + 57.5) in pg.inner_text('#grandTotal'), 'adds a per diem and updates totals')
    with pg.expect_download() as d:
        pg.click('#csvBtn')
    rows = list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
    check(rows[0][:4] == ['Date', 'Amount', 'Kind', 'Budget account'] and len(rows) == n0 + 3 and any('Batteries' in r[6] for r in rows), 'CSV lists every expense')
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    check('Batteries' in pg.inner_text('#report'), 'prints the expense report')
    data = saved_project(pg, fake)
    ex = next(e for e in data['expenses'] if e.get('description') == 'Batteries')
    a = next(x for x in data['assets'] if x['id'] == ex['receiptAssetId'])
    check(a['type'] == 'receipt' and a['relativePath'].startswith('receipts/2026-05-13-') and ex['amount'] == 12.5 and ex['accountId'] == 'account-2400', 'saves the expense and the receipt asset')
    check(data['callSheets'] == original['callSheets'] and data['budget'] == original['budget'], 'other data is unchanged')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_festivals(browser, fake):
    ctx, pg, errs = new_page(browser, 'festival-submissions', fake, fixed_today('2026-11-01'))
    open_sample(pg, fake)
    names = [t.split('\n')[0] for t in pg.locator('#rows .row .nm').all_inner_texts()]
    check(names == ['Riverbend Documentary Festival', 'Northern Light Film Festival', 'Prairie Docs', 'Eastgate Shorts'], 'planned first, then submitted, accepted, declined last %s' % names)
    check('Next screening Mar 12, 2027 · 19:00 · Prairie Theater (fictional)' in pg.inner_text('[data-id="festival-prairie"]') and 'Waiver code RIVER-WAIVE' in pg.inner_text('[data-id="festival-riverbend"]'), 'rows show the next screening and waiver codes')
    check('Mar 12, 2027' in pg.inner_text('#screenList') and pg.locator('#screenList li').count() == 1, 'lists upcoming screenings beside the list')
    check('$60' in pg.inner_text('#stats') and '$45' in pg.inner_text('#stats'), 'adds up planned and submitted fees')
    pg.click('[data-filter="accepted"]')
    check(pg.locator('#rows .row').count() == 1 and 'Accepted 1' in pg.inner_text('#filters'), 'filters by status, with counts')
    pg.click('[data-filter="all"]')
    pg.fill('#search', 'river-waive')
    check(pg.locator('#rows .row').count() == 1, 'searches waiver codes')
    pg.fill('#search', 'theater')
    check(pg.locator('#rows .row').count() == 1 and 'Prairie' in pg.inner_text('#rows'), 'searches screening venues')
    pg.fill('#search', '')

    pg.click('#addBtn')
    check(pg.is_visible('#editor') and not pg.is_visible('#scRows'), 'add opens the editor, with no screenings until accepted')
    pg.fill('#f-name', 'Test Fest'); pg.fill('#f-deadline', '2026-11-10'); pg.fill('#f-fee', '30'); pg.fill('#f-url', 'javascript:alert(1)')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    pg.click('#addBtn')
    pg.fill('#f-name', 'Old Fest'); pg.fill('#f-deadline', '2026-10-25'); pg.fill('#f-url', 'https://example.org/old')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    names = [t.split('\n')[0] for t in pg.locator('#rows .row .nm').all_inner_texts()]
    check(names[:4] == ['Test Fest', 'Riverbend Documentary Festival', 'Old Fest', 'Northern Light Film Festival'], 'upcoming planned deadlines come first, passed ones after %s' % names)
    check('Deadline soon' in pg.inner_text('[data-id]:has-text("Test Fest")') and 'In 9 days' in pg.inner_text('#rows .row >> nth=0'), 'flags a deadline within 14 days')
    old = pg.locator('#rows .row', has_text='Old Fest')
    check('Deadline passed' in old.inner_text() and 'Passed 7 days ago' in old.inner_text() and '2 due' not in pg.inner_text('#count'), 'flags a passed deadline')
    check(old.locator('a[href="https://example.org/old"][rel="noopener noreferrer"]').count() == 1 and pg.locator('#rows a').count() == 2, 'only http and https links are made clickable')
    check('1 due in the next two weeks' in pg.inner_text('#count') and '1 planned deadline passed' in pg.inner_text('#count'), 'counts due and passed deadlines')
    rem = pg.inner_text('#oftReminders')
    check('Test Fest is in 9 days, on Nov 10, 2026' in rem and "Old Fest's deadline was Oct 25, 2026" in rem and pg.locator('#oftReminders li').count() == 2, 'reminds you of deadlines coming up and passed')

    pg.click('#rows .row >> nth=0 >> .what')
    pg.select_option('#f-status', 'submitted')
    check(pg.input_value('#f-submitted') == '2026-11-01', 'submitting defaults the date to today')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    pg.click('[data-edit="festival-northern-light"]')
    pg.select_option('#f-status', 'accepted')
    check(pg.is_visible('#scRows') or pg.is_visible('#addScreeningBtn'), 'accepted shows the screening dates')
    pg.click('#addScreeningBtn')
    row = pg.locator('#scRows .sc-row').last
    row.locator('.sc-date').fill('2026-12-05'); row.locator('.sc-time').fill('7:30 pm'); row.locator('.sc-venue').fill('Main Hall (fictional)')
    pg.click('#addScreeningBtn')
    pg.locator('#scRows .sc-row').last.locator('.sc-date').fill('2026-12-06')
    pg.select_option('#f-laurel', 'winner'); pg.fill('#f-award', 'Audience Award'); pg.fill('#f-sfee', '500'); pg.fill('#f-travel', 'Two hotel nights'); pg.fill('#f-travelCost', '400')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    nlr = pg.inner_text('[data-id="festival-northern-light"]')
    check('Winner: Audience Award, laurel files to get' in nlr and 'Screening fee $500, not paid yet' in nlr and 'Travel: Two hotel nights, costs you $400' in nlr, 'tracks laurels, screening fees and travel')
    check('$500' in pg.inner_text('#stats') and 'screening fees still owed to you' in pg.inner_text('#stats') and '$400' in pg.inner_text('#stats'), 'adds up screening fees owed and travel')
    names = [t.split('\n')[0] for t in pg.locator('#rows .row .nm').all_inner_texts()]
    check(names[-3:] == ['Northern Light Film Festival', 'Prairie Docs', 'Eastgate Shorts'] and 'Next screening Dec 5, 2026' in pg.inner_text('[data-id="festival-northern-light"]') and '2 screenings' in pg.inner_text('[data-id="festival-northern-light"]'), 'accepted festivals sort by next screening')
    check(pg.locator('#screenList li').count() == 3 and 'Northern Light' in pg.locator('#screenList li').first.inner_text(), 'the screenings list is in date order')
    pg.click('[data-edit="festival-northern-light"]')
    pg.locator('#scRows .sc-row').nth(1).locator('[data-delsc]').click()
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check(pg.locator('#screenList li').count() == 2, 'removes a screening')

    with pg.expect_download() as d:
        pg.click('#csvBtn')
    rows = list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
    nl = next(r for r in rows if r[0] == 'Northern Light Film Festival')
    check(rows[0] == ['Festival', 'Status', 'Deadline', 'Platform', 'Fee', 'Waiver code', 'Submitted', 'Screenings', 'Laurel', 'Screening fee', 'Screening fee paid', 'Travel covered', 'Travel cost', 'Link', 'Notes', 'Notification date', 'Festival starts', 'Festival ends', 'City', 'Country'] and len(rows) == 7
          and nl[8] == 'Winner: Audience Award' and nl[9] == '500' and nl[10] == 'No' and nl[12] == '400'
          and nl[1] == 'Accepted' and nl[4] == '45' and nl[7] == '2026-12-05 7:30 pm Main Hall (fictional)' and next(r for r in rows if r[0] == 'Test Fest')[6] == '2026-11-01'
          and next(r for r in rows if r[0] == 'Riverbend Documentary Festival')[5] == 'RIVER-WAIVE', 'CSV lists every festival with fees, waiver codes and screenings')

    pg.click('[data-edit="festival-eastgate"]'); pg.click('#deleteBtn'); pg.wait_for_timeout(200)
    with pg.expect_download() as d:
        pg.click('#listSaveBtn')
    shared = json.loads(open(d.value.path(), encoding='utf-8').read())
    rb = next(x for x in shared['items'] if x['name'] == 'Riverbend Documentary Festival')
    check(shared['kind'] == 'festivals' and len(shared['items']) == 5 and rb['usualDeadline'] == '01-15' and rb['fee'] == 60 and 'waiverCode' not in rb and 'notes' not in rb, 'saves a festival list with usual deadlines, without codes or notes')
    with pg.expect_file_chooser() as fc:
        pg.click('#listOpenBtn')
    fc.value.set_files(str(root / 'samples/shared-festival-list.json')); pg.wait_for_selector('#oftListDialog[open]')
    check(pg.locator('#oftListItems input:disabled').count() == 1 and 'Harbor Lights' in pg.inner_text('#oftListItems'), 'opens a shared festival list, marking festivals already in the project')
    pg.click('#oftListAdd'); pg.wait_for_timeout(200)
    check('Harbor Lights Nonfiction' in pg.inner_text('#rows') and 'Early Jan 10, 2027 $30' in pg.inner_text('#rows'), 'adds the festivals with their next deadlines')
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    rep = pg.inner_text('#report')
    check('Test Fest' in rep and 'Main Hall' in rep and 'Eastgate' not in rep and 'The River Keeps' in rep, 'prints the list')
    data = saved_project(pg, fake)
    f = {x['id']: x for x in data['festivals']}
    hl = next(x for x in data['festivals'] if x['name'] == 'Harbor Lights Nonfiction')
    nlf = f['festival-northern-light']
    check(hl['deadline'] == '2027-03-01' and hl['deadlines'][0]['date'] == '2027-01-10' and hl['deadlines'][0]['fee'] == 30 and hl['status'] == 'planned' and hl['notifyDate'] == '2027-04-30'
          and nlf['laurel'] == 'winner' and nlf['laurelAward'] == 'Audience Award' and nlf['screeningFee'] == 500 and nlf['travelSupport'] == 'Two hotel nights' and nlf['travelCost'] == 400, 'saves list festivals, laurels, fees and travel')
    check(len(data['festivals']) == 7 and f['festival-northern-light']['status'] == 'accepted' and f['festival-northern-light']['fee'] == 45 and len(f['festival-northern-light']['screenings']) == 1
          and f['festival-prairie']['screenings'][0]['note'] == 'Q&A after' and any(x.get('url') == 'https://example.org/old' for x in data['festivals']), 'festivals are saved')
    check(any(x.get('url') == 'javascript:alert(1)' for x in data['festivals']), 'a link that is not http or https is kept as text')
    original = json.loads(sample)
    check(data['people'] == original['people'] and data['grants'] == original['grants'] and data['treatment'] == original['treatment'], "other tools' data is unchanged")
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_press_list(browser, fake):
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'press-list', fake, fixed_today('2026-11-01'))
    open_sample(pg, fake)
    names = [t.split('\n')[0] for t in pg.locator('#rows .row .nm').all_inner_texts()]
    check(names == ['Hammond Gazette', 'Rivers Remembered podcast'] and 'Covered the film' in pg.inner_text('[data-id="outlet-gazette"]'), 'lists outlets with where each stands %s' % names)
    pg.click('[data-filter="none"]')
    check(pg.locator('#rows .row').count() == 1, 'filters outlets with no screener sent')
    pg.click('[data-filter="all"]'); pg.select_option('#beatFilter', 'Local history')
    check(pg.locator('#rows .row').count() == 1 and 'Hammond Gazette' in pg.inner_text('#rows'), 'filters by beat')
    pg.select_option('#beatFilter', ''); pg.fill('#search', 'flood')
    check(pg.locator('#rows .row').count() == 1, 'searches coverage headlines')
    pg.fill('#search', '')
    check(pg.is_hidden('#oftReminders'), 'no reminders when nothing is due')
    pg.click('[data-edit="outlet-river-pod"]')
    pg.fill('#f-follow', '2026-11-03'); pg.fill('#f-followWhat', 'an interview slot')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check('Follow up with Rivers Remembered podcast about an interview slot by' in pg.inner_text('#oftReminders'), 'reminds you to follow up')
    pg.click('#oftReminders [data-rem-dismiss]'); pg.wait_for_timeout(100)
    check(pg.is_hidden('#oftReminders'), 'dismisses a reminder')
    pg.click('[data-edit="outlet-river-pod"]')
    pg.fill('#shDate', '2026-10-30'); pg.select_option('#shWho', label='Dev Anand'); pg.fill('#shUrl', 'https://screeners.example.org/podcast')
    pg.click('#shAddBtn')
    check('screeners.example.org/podcast' in pg.inner_text('#shLog') and 'To Dev Anand' in pg.inner_text('#shLog'), 'logs a screener sent to a person')
    pg.fill('#scrTitle', 'Press night'); pg.fill('#scrDate', '2027-01-20'); pg.fill('#scrPlace', 'Riverside Cinema'); pg.click('#scrAddBtn')
    check(pg.input_value('#rvScr') != '' and 'Press night' in pg.inner_text('#rvScr'), 'adds a screening and offers it for RSVPs')
    pg.select_option('#rvStatus', 'yes'); pg.select_option('#rvWho', label='Dev Anand'); pg.click('#rvAddBtn')
    check('Press night' in pg.inner_text('#rvLog') and 'Coming' in pg.inner_text('#rvLog'), 'records an RSVP')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check('Coming to a screening' in pg.inner_text('[data-id="outlet-river-pod"]'), 'an RSVP moves the outlet along')
    pg.click('[data-edit="outlet-river-pod"]')
    pg.fill('#cvDate', '2027-01-25'); pg.select_option('#cvKind', 'review'); pg.fill('#cvHeadline', 'A quiet film about a loud river'); pg.fill('#cvUrl', 'javascript:alert(1)')
    pg.click('#cvAddBtn')
    check(pg.locator('#cvLog a').count() == 0 and 'A quiet film' in pg.inner_text('#cvLog'), 'only web links are made clickable')
    pg.fill('#cvHeadline', 'A quiet film about a loud river'); pg.fill('#cvUrl', 'https://riverspod.example.org/episodes/12')
    pg.click('#cvAddBtn')
    check(pg.locator('#cvLog a').count() == 1, 'a web link is clickable')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check('Covered the film' in pg.inner_text('[data-id="outlet-river-pod"]') and 'riverspod' not in pg.inner_text('#steps') and 'A quiet film' in pg.inner_text('#steps'), 'logged coverage shows in the list and the sidebar')
    with pg.expect_download() as d:
        pg.click('#csvBtn')
    rows = list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
    pod = next(r for r in rows if r[0] == 'Rivers Remembered podcast')
    check(rows[0][:3] == ['Outlet', 'Kind', 'Status'] and pod[4] == 'Environment and water' and pod[5] == '1' and 'Press night: Coming (Dev Anand)' in pod[7] and pod[9] == '2027-01-25', 'CSV lists outlets with beats, screeners, RSVPs and coverage')
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    check('Hammond Gazette' in pg.inner_text('#report') and 'Local history' in pg.inner_text('#report'), 'prints the list')
    data = saved_project(pg, fake)
    o = {x['id']: x for x in data['pressOutlets']}['outlet-river-pod']
    new = next(s for s in data['screenings'] if s['title'] == 'Press night')
    check(o['screeners'][0]['contactId'] == 'contact-pod-host' and o['rsvps'][0]['screeningId'] == new['id'] and o['rsvps'][0]['status'] == 'yes' and len(o['coverage']) == 2 and o['coverage'][1]['url'].startswith('https://') and new['place'] == 'Riverside Cinema' and len(data['screenings']) == 3, 'the outlet and its screening are saved')
    check(o['followUpDate'] == '2026-11-03' and o['followUpWhat'] == 'an interview slot' and o['dismissedReminders'] == ['follow:2026-11-03'], 'the follow-up and dismissed reminder are saved')
    check(data['pressOutlets'][0] == original['pressOutlets'][0] and data['funders'] == original['funders'] and data['callSheets'] == original['callSheets'], 'other data is unchanged')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_partner_crm(browser, fake):
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'partner-crm', fake, fixed_today('2026-11-01'))
    open_sample(pg, fake)
    names = [t.split('\n')[0] for t in pg.locator('#rows .row .nm').all_inner_texts()]
    check(names == ['River Valley Trust', 'Hammond Public Library'] and 'Library premiere' in pg.inner_text('[data-id="partner-library"]'), 'lists partners, soonest next step first, with their screenings %s' % names)
    check(pg.locator('#scrList li').count() == 2 and '1 partner' in pg.inner_text('#scrList'), 'lists screenings with how many partners are in each')
    pg.click('[data-filter="talking"]')
    check(pg.locator('#rows .row').count() == 1, 'filters by stage')
    pg.click('[data-filter="all"]'); pg.fill('#search', 'priya')
    check(pg.locator('#rows .row').count() == 1, 'searches the people at each partner')
    pg.fill('#search', '')
    pg.click('[data-edit="partner-river-trust"]')
    pg.click('#addContactBtn'); row = pg.locator('#cRows .c-row').last
    row.locator('.c-name').fill('Sam Whitaker'); row.locator('.c-title').fill('Outreach lead')
    pg.click('#addStepBtn'); step = pg.locator('#nRows .n-row').last
    step.locator('.n-due').fill('2026-11-10'); step.locator('.n-by').select_option('them'); step.locator('.n-text').fill('Confirm the panelists')
    pg.check('#scrChecks input[value="screening-library"]')
    pg.fill('#scrTitle', 'Spring panel'); pg.fill('#scrDate', '2027-03-01'); pg.fill('#scrPlace', 'Riverside'); pg.click('#scrAddBtn')
    check('Spring panel' in pg.inner_text('#scrChecks') and pg.is_checked('#scrChecks input:last-of-type'), 'adds a screening and links it')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    t = pg.inner_text('[data-id="partner-river-trust"]')
    check('Next: Confirm the panelists, due Nov 10, 2026' in t and 'Spring panel' in t and 'Library premiere' in t, 'saves people, commitments and screenings')
    pg.click('[data-done="partner-river-trust|commitment-trust-1"]'); pg.wait_for_timeout(200)
    check(pg.locator('#steps li').count() == 2, 'ticking a commitment marks it done')
    with pg.expect_download() as d:
        pg.click('#csvBtn')
    rows = list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
    trust = next(r for r in rows if r[0] == 'River Valley Trust')
    check(rows[0][:3] == ['Organization', 'Kind', 'Stage'] and 'Sam Whitaker, Outreach lead' in trust[3] and 'Spring panel' in trust[4] and trust[5] == 'Confirm the panelists' and trust[6] == '2026-11-10', 'CSV lists partners with people, screenings and the next step')
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    check('Hammond Public Library' in pg.inner_text('#report') and 'Priya Nair' in pg.inner_text('#report'), 'prints the list')
    data = saved_project(pg, fake)
    p = {x['id']: x for x in data['partners']}['partner-river-trust']
    spring = next(s for s in data['screenings'] if s['title'] == 'Spring panel')
    check(set(p['screeningIds']) == {'screening-grain-elevator', 'screening-library', spring['id']} and p['commitments'][0]['done'] is True and p['commitments'][1]['by'] == 'them' and len(data['screenings']) == 3, 'the partner and its screening are saved')
    check(data['partners'][0] == original['partners'][0] and data['pressOutlets'] == original['pressOutlets'] and data['funders'] == original['funders'], 'other data is unchanged')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_screening_edit(browser, fake):
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'press-list', fake, fixed_today('2026-11-01'))
    open_sample(pg, fake)
    check(pg.locator('#scrList li').count() == 2 and '1 RSVP' in pg.inner_text('#scrList'), 'the press list shows screenings with their RSVPs')
    pg.click('[data-edit-screening="screening-library"]')
    check(pg.is_visible('#oftScreeningDialog') and pg.input_value('#oftScrTitle') == 'Library premiere', 'opens a saved screening to edit')
    pg.fill('#oftScrTitle', 'Library premiere night'); pg.fill('#oftScrDate', '2027-02-07')
    pg.click('#oftScrSave'); pg.wait_for_timeout(200)
    check(not pg.is_visible('#oftScreeningDialog') and 'Library premiere night' in pg.inner_text('#scrList') and 'Feb 7, 2027' in pg.inner_text('#scrList'), 'saves the edited screening')
    pg.click('[data-edit-screening="screening-grain-elevator"]')
    pg.click('#oftScrRemove')
    warn = pg.inner_text('#oftScrWarn')
    check('River Valley Trust' in warn and '1 press RSVP' in warn and pg.is_visible('#oftScreeningDialog'), 'warns which partners and RSVPs refer to a screening before removing it: %s' % warn)
    pg.click('#oftScrRemove'); pg.wait_for_timeout(200)
    check(pg.locator('#scrList li').count() == 1 and 'Community preview' not in pg.inner_text('#scrList'), 'removes the screening after the warning')
    data = saved_project(pg, fake)
    lib = next(s for s in data['screenings'] if s['id'] == 'screening-library')
    parts = {x['id']: x for x in data['partners']}
    gaz = next(o for o in data['pressOutlets'] if o['id'] == 'outlet-gazette')
    check(len(data['screenings']) == 1 and lib['title'] == 'Library premiere night' and lib['date'] == '2027-02-07' and lib['place'] == 'Hammond Public Library', 'the edit is saved and other fields kept')
    check('screeningIds' not in parts['partner-river-trust'] and parts['partner-library']['screeningIds'] == ['screening-library'] and 'rsvps' not in gaz, 'links to the removed screening are removed too')
    check(data['funders'] == original['funders'] and data['people'] == original['people'], 'other data is unchanged')
    ctx.close()
    ctx, pg, errs2 = new_page(browser, 'partner-crm', fake, fixed_today('2026-11-01'))
    open_sample(pg, fake)
    pg.click('[data-edit-screening="screening-library"]')
    pg.fill('#oftScrPlace', 'Hammond Library, main hall'); pg.click('#oftScrSave'); pg.wait_for_timeout(200)
    check('Hammond Library, main hall' in pg.inner_text('#scrList'), 'the partner CRM edits screenings too')
    check(not errs and not errs2, 'no page errors %s %s' % (errs, errs2))
    ctx.close()

def test_discussion_guide(browser, fake):
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'discussion-guide', fake)
    open_sample(pg, fake)
    check('Riverside has flooded three times' in pg.input_value('#synopsis'), 'starts from the treatment synopsis')
    credit_preview = pg.inner_text('#creditsPreview')
    check('Hammond Public Library' in pg.inner_text('#partnerList') and 'Directed by' in credit_preview
          and 'Shall We Gather at the River' in credit_preview and 'Riverbed Ambience 04' in credit_preview
          and 'The River Keeps (Main Title)' not in credit_preview and 'Riverside Courier (defunct)' not in credit_preview,
          'shows project credits, including current music and archival credits')
    pg.fill('#synopsis', 'A screening-specific synopsis for this audience.')
    pg.fill('#themes', 'Memory and history\nCommunity preparedness')
    pg.fill('#questions', 'What moment stayed with you?\nWhat should a town owe its neighbors?')
    pg.fill('#resourceNotes', 'Flood readiness: https://example.org/prepare')
    pg.check('[data-partner="partner-library"]')
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    report = pg.inner_text('#report')
    check('A screening-specific synopsis' in report and 'Community preparedness' in report and 'What moment stayed with you?' in report
          and 'Flood readiness' in report and 'Hammond Public Library' in report and 'library.example.org' in report
          and 'Shall We Gather at the River' in report and 'Riverside County Historical Society' in report,
          'prints the synopsis, themes, questions, resources and selected organization')
    bm = '<!DOCTYPE NETSCAPE-Bookmark-file-1><DL><DT><A HREF="https://example.org/prepare">Flood readiness</A><DT><A HREF="https://example.org/levee-board">Levee board meetings</A><DT><A HREF="javascript:alert(1)">Not a link</A></DL>'
    pg.set_input_files('#resInput', files=[{'name': 'bookmarks.html', 'mimeType': 'text/html', 'buffer': bm.encode()}]); pg.wait_for_timeout(200)
    check(pg.input_value('#resourceNotes').endswith('Levee board meetings — https://example.org/levee-board') and pg.input_value('#resourceNotes').count('example.org/prepare') == 1 and 'already there' in pg.inner_text('#toast'), 'adds resources from exported bookmarks, once each')
    pg.set_input_files('#resInput', files=[{'name': 'orgs.csv', 'mimeType': 'text/csv', 'buffer': 'Name,Website\nRiver Valley Trust,https://example.org/trust\n'.encode()}]); pg.wait_for_timeout(200)
    check('River Valley Trust — https://example.org/trust' in pg.input_value('#resourceNotes'), 'adds resources from a CSV file')
    pg.fill('#verName', 'High school students'); pg.click('#verAdd'); pg.wait_for_timeout(100)
    check(pg.input_value('#verSel') != '' and pg.input_value('#synopsis') == 'A screening-specific synopsis for this audience.' and 'High school students' in pg.inner_text('#verHint'), 'makes a guide for another audience, starting from the open one')
    pg.fill('#questions', 'What would you ask the levee board?')
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    check('Screening discussion guide for High school students' in pg.inner_text('#report') and 'What would you ask the levee board?' in pg.inner_text('#report') and 'What moment stayed with you?' not in pg.inner_text('#report'), 'prints the guide for that audience')
    pg.select_option('#verSel', ''); pg.wait_for_timeout(100)
    check(pg.input_value('#questions').startswith('What moment stayed with you?'), 'the main guide is unchanged')
    data = saved_project(pg, fake)
    guide = data['discussionGuide']
    v = guide['versions'][0]
    check(v['audience'] == 'High school students' and v['questions'] == 'What would you ask the levee board?' and v['partnerIds'] == ['partner-library'], 'saves the guide for each audience')
    check(guide['synopsis'] == 'A screening-specific synopsis for this audience.' and guide['themes'] == 'Memory and history\nCommunity preparedness'
          and guide['questions'].startswith('What moment stayed with you?') and guide['resourceNotes'].startswith('Flood readiness')
          and guide['partnerIds'] == ['partner-library'], 'saves the guide content and partner selection')
    check(data['project'] == original['project'] and data['partners'] == original['partners'] and data['credits'] == original['credits']
          and data['treatment'] == original['treatment'], 'source project, partner and credit records stay unchanged')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_archive_log(browser, fake):
    original = json.loads(sample)
    original_asset = next(a for a in original['assets'] if a['id'] == 'asset-card-a001')
    ctx, pg, errs = new_page(browser, 'archive-log', fake)
    open_sample(pg, fake)

    pg.click('#addBtn')
    pg.select_option('#f-asset', 'asset-card-a001')
    pg.fill('#f-copyLabel', 'Off-site drive 1')
    pg.fill('#f-copiedAt', '2026-05-13')
    pg.fill('#f-location', 'Locked cabinet, second location')
    pg.fill('#f-hashList', 'SHA256 A001/clip001.mov abc123')
    pg.fill('#f-nextCheck', '2001-01-01')
    pg.fill('#f-checkDate', '2026-05-14')
    pg.select_option('#f-checkResult', 'partial')
    pg.fill('#f-checkNotes', 'One folder needs another look.')
    pg.click('#recordCheckBtn')
    check('Partial or needs review' in pg.inner_text('#checkHistory'), 'read-back result appears in check history before saving')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check(pg.locator('#rows tr').count() == 1 and 'Overdue by' in pg.inner_text('#rows'), 'copy is listed and its overdue check is flagged')
    check('A001' in pg.inner_text('#dueList')
          and pg.locator('#stats .stat').all_inner_texts() == ['1\narchived copies', '%d\nproject assets' % len(json.loads(sample)['assets']), '1\noverdue checks', '1/1\nwith a hash manifest'],
          'summary shows the due copy and project totals')
    pg.select_option('#statusFilter', 'overdue')
    check(pg.locator('#rows tr').count() == 1, 'overdue filter shows the matching copy')
    pg.select_option('#statusFilter', '')
    with pg.expect_download() as d:
        pg.click('#csvBtn')
    archive_csv = open(d.value.path(), encoding='utf-8-sig').read()
    check('SHA256 A001/clip001.mov abc123' in archive_csv and 'One folder needs another look.' in archive_csv,
          'archive CSV includes the full hash manifest and read-back history')

    pg.click('#addBtn')
    pg.select_option('#f-asset', '__new__')
    check(not pg.is_hidden('#newAssetFields'), 'new project asset fields appear when selected')
    pg.fill('#f-assetName', 'Festival master')
    pg.fill('#f-assetType', 'master')
    pg.fill('#f-assetPath', 'masters/festival-master.mov')
    pg.fill('#f-copiedAt', '2026-05-15')
    pg.fill('#f-location', 'Off-site storage')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check(pg.locator('#rows tr').count() == 2 and 'Festival master' in pg.inner_text('#rows'), 'new asset and first copy are added together')
    check('A001' in pg.inner_text('#offsiteList') and 'Festival master' not in pg.inner_text('#offsiteList') and pg.locator('#rows tr:has-text("Festival master") .tag.good:has-text("Off-site")').count() == 1, 'lists assets with no off-site copy, reading cloud and off-site locations as off-site')
    pg.select_option('#statusFilter', 'nooffsite')
    check(pg.locator('#rows tr').count() == 1 and 'A001' in pg.inner_text('#rows'), 'filters to assets with no off-site copy')
    pg.select_option('#statusFilter', '')
    pg.click('#offsiteList [data-edit-copy]'); pg.check('#f-offsite'); pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check('Every asset with a copy has one off-site' in pg.inner_text('#offsiteList'), 'marks a copy as off-site')
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    pg.emulate_media(media='print')
    check('Festival master' in pg.inner_text('#report') and 'Locked cabinet, second location' in pg.inner_text('#report'),
          'print report includes the assets, storage locations and checks')
    pg.emulate_media(media='screen')

    with pg.expect_download() as d:
        pg.click('#projectCsvBtn')
        pg.locator('#projectCsvCollection').select_option('assets')
        pg.click('#projectCsvForm button[type=submit]')
    assets_csv = open(d.value.path(), encoding='utf-8-sig').read()
    check('archiveCopies' in assets_csv and 'SHA256 A001/clip001.mov abc123' in assets_csv,
          'project asset CSV includes the nested archive records')

    if fake:
        pg.click('#saveBtn'); pg.wait_for_timeout(300)
        data = json.loads(pg.evaluate('window.__file.text'))
    else:
        with pg.expect_download() as d:
            pg.click('#saveBtn')
        data = json.loads(open(d.value.path(), encoding='utf-8').read())
    asset = next(a for a in data['assets'] if a['id'] == 'asset-card-a001')
    copy = asset['archiveCopies'][0]
    check(copy['storageLocation'] == 'Locked cabinet, second location' and copy['hashList'].startswith('SHA256')
          and copy['checks'][0]['result'] == 'partial' and copy['nextCheckDate'] == '2001-01-01' and copy['offsite'] is True,
          'saves copy location, manifest, next-check date and manual check history')
    check({k: v for k, v in asset.items() if k != 'archiveCopies'} == original_asset
          and data['callSheets'] == original['callSheets'] and data['musicCueSheet'] == original['musicCueSheet'],
          "other asset fields and project collections stay unchanged")
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_festival_strategy(browser, fake):
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'festival-strategy', fake)
    open_sample(pg, fake)
    rows = pg.locator('#rows .row').all_inner_texts()
    check(len(rows) == 4 and 'Prairie Docs' in rows[0] and 'Riverbend' in rows[2], 'lists festivals in date order')
    nl = pg.inner_text('[data-id="festival-northern-light"]')
    check('World premiere' in nl and 'Prairie Docs screens first and ends this premiere' in nl, 'flags a premiere lost to an earlier festival')
    check('Ends the premiere at Northern Light' in pg.inner_text('[data-id="festival-prairie"]'), 'flags the earlier festival too')
    check('Northern Light' in pg.inner_text('#hear') and '$105.00' in pg.inner_text('#fees') and '$165.00' in pg.inner_text('#fees'), 'lists whose answer to wait for, and totals the fees')
    pg.click('[data-edit="festival-riverbend"]'); pg.select_option('#f-premiere', 'city')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check('screens first' not in pg.inner_text('[data-id="festival-riverbend"]') and 'Riverbend premiere' in pg.inner_text('[data-id="festival-riverbend"]'), 'a city premiere in another city has no clash')
    pg.click('[data-edit="festival-northern-light"]'); pg.check('#f-okHome'); pg.fill('#f-rules', 'Geo-blocked online screenings are fine')
    pg.fill('#tiers [data-label="Early"] .t-date', '2026-10-01'); pg.fill('#tiers [data-label="Early"] .t-fee', '30')
    pg.fill('#tiers [data-label="Regular"] .t-date', '2026-12-01'); pg.fill('#tiers [data-label="Regular"] .t-fee', '45')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    nl = pg.inner_text('[data-id="festival-northern-light"]')
    check('screens first' not in nl and 'Allows screenings at home · Geo-blocked online screenings are fine' in nl and 'Early Oct 1, 2026' in nl and 'Regular Dec 1, 2026' in nl, "follows a festival's own premiere rules and shows its deadline tiers")
    pg.click('#addBtn'); pg.fill('#f-name', 'Harbor Lights'); pg.select_option('#f-premiere', 'international'); pg.fill('#f-country', 'France'); pg.select_option('#f-region', 'Europe')
    pg.fill('#f-start', '2027-06-01'); pg.fill('#f-end', '2027-05-01')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check(pg.is_visible('#editor'), 'an end date before the start is refused')
    pg.fill('#f-end', '2027-06-07'); pg.fill('#f-fee', '50')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    harbor = pg.locator('#rows .row').filter(has=pg.locator('.nm', has_text='Harbor Lights')).inner_text()
    check('Harbor Lights' in harbor and 'If Northern Light Film Festival takes it, you lose this premiere' in harbor, 'warns that a festival abroad could cost an international premiere')
    pg.fill('#homeCountry', 'Canada'); pg.locator('#homeCountry').dispatch_event('change'); pg.wait_for_timeout(100)
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    check('Festival strategy' in pg.inner_text('#report') and 'Harbor Lights' in pg.inner_text('#report'), 'prints the run')
    with pg.expect_download() as d:
        pg.click('#csvBtn')
    rows = list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
    check(rows[0][:3] == ['Festival', 'Tier', 'Premiere'] and len(rows) == 6 and rows[1][0] == 'Prairie Docs', 'CSV lists the run in date order')
    check(next(r for r in rows if r[0] == 'Northern Light Film Festival')[-1] == 'Early 2026-10-01 30; Regular 2026-12-01 45', 'CSV has the deadline tiers')
    data = saved_project(pg, fake)
    f = {x['name']: x for x in data['festivals']}
    check(f['Harbor Lights']['fee'] == 50 and f['Harbor Lights']['premiere'] == 'international' and f['Riverbend Documentary Festival']['premiere'] == 'city'
          and f['Riverbend Documentary Festival']['waiverCode'] == 'RIVER-WAIVE' and data['festivalStrategy']['homeCountry'] == 'Canada', 'saves festivals and keeps the submission tracker fields')
    nlf = f['Northern Light Film Festival']
    check(nlf['premiereAllows'] == ['home'] and nlf['premiereRules'] == 'Geo-blocked online screenings are fine' and [(t['label'], t['date'], t['fee']) for t in nlf['deadlines']] == [('Early', '2026-10-01', 30), ('Regular', '2026-12-01', 45)], 'saves premiere rules and deadline tiers')
    check(data['people'] == original['people'] and data['screenings'] == original['screenings'], 'other data is unchanged')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_press_notes(browser, fake):
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'press-notes', fake)
    open_sample(pg, fake)
    check('From the project' in pg.inner_text('[data-key="logline"]') and 'Written' in pg.inner_text('[data-key="directorStatement"]') and 'Not done yet' in pg.inner_text('[data-key="aboutProduction"]'), 'marks what is written, from the project or still to do')
    check('Directed by Lena Ward' in pg.inner_text('[data-key="credits"]') and 'Prairie Docs' in pg.inner_text('[data-key="festivals"]') and 'Priya Nair (no bio yet)' in pg.inner_text('[data-key="bios"]'), 'pulls credits, festivals and bios from the project')
    pg.click('[data-edit="bios"]'); pg.fill('[data-bio="person-priya-nair"]', 'Priya Nair edits documentaries.'); pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check('Written' in pg.inner_text('[data-key="bios"]'), 'writes a bio')
    pg.click('[data-edit="shortSynopsis"]'); pg.click('#useTreatment')
    check(pg.input_value('#f-text').startswith('Riverside has flooded'), 'copies the treatment synopsis')
    pg.fill('#f-text', 'A town remembers its floods.'); pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    pg.click('[data-edit="aboutProduction"]'); pg.check('#f-hide'); pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check('Left out' in pg.inner_text('[data-key="aboutProduction"]'), 'leaves a section out')
    pg.click('#addBtn')
    pg.set_input_files('#stillInput', files=[{'name': 'porch.png', 'mimeType': 'image/png', 'buffer': TINY_PNG}])
    pg.wait_for_function("document.querySelectorAll('#stillList [data-still]').length === 2")
    pg.fill('#still-cap-1', 'Ruth on her porch'); pg.fill('#still-cred-1', 'Lena Ward'); pg.click('[data-up="1"]')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check(pg.locator('#thumbs img').count() == 2 and pg.get_attribute('#thumbs img >> nth=0', 'alt') == 'Ruth on her porch', 'adds and orders stills')
    pg.click('[data-edit="stills"]')
    check(pg.locator('#libList [data-lib="asset-still-porch"]').count() == 1, 'offers stills from the stills library')
    pg.click('#libList [data-lib="asset-still-porch"]'); pg.click('[data-del="1"]'); pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check(pg.locator('#thumbs img').count() == 2, 'adds a still from the library and takes one out')
    pg.click('[data-edit="contacts"]'); pg.click('#addContactBtn'); pg.fill('#c-role-1', 'Publicist'); pg.fill('#c-name-1', 'Jo Park'); pg.fill('#c-email-1', 'jo@example.com')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check('Not done yet' in pg.inner_text('[data-key="qa"]') and 'Not done yet' in pg.inner_text('[data-key="quotes"]'), 'has Q&A and press quotes sections')
    pg.click('[data-edit="qa"]'); pg.fill('#qa-q-0', 'Why the river?'); pg.fill('#qa-a-0', 'Because it floods every spring.'); pg.click('#addQaBtn'); pg.fill('#qa-q-1', 'How long did you film?'); pg.fill('#qa-a-1', 'Three springs.')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check('2 questions' in pg.inner_text('[data-key="qa"]'), 'writes a Q&A')
    pg.click('[data-edit="quotes"]')
    check('A film about the river that floods every spring' in pg.inner_text('#coverList'), 'offers coverage from the press list to quote')
    pg.click('#coverList [data-cover="coverage-gazette-1"]'); pg.fill('#qt-t-0', 'Quietly devastating.')
    check(pg.input_value('#qt-o-0') == 'Hammond Gazette' and pg.locator('#coverList [data-cover]').count() == 0, 'fills in where the quote is from')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    r = pg.inner_text('#report')
    check('Press notes' in r and 'A town remembers its floods.' in r and 'Directed by' in r and 'Priya Nair edits documentaries.' in r and 'Photo: Lena Ward' in r and 'Jo Park' in r and 'About the production' not in r and '1.85:1' in r, 'prints the press notes')
    check('“Quietly devastating.”' in r and 'Hammond Gazette' in r and 'Why the river?' in r and 'Three springs.' in r, 'prints the quotes and the Q&A')
    folder = root / 'tests' / '.tmp-epk' / 'full-size'
    folder.mkdir(parents=True, exist_ok=True)
    big = TINY_PNG + b'full size'
    (folder / 'still-porch.jpg').write_bytes(big)
    pg.click('#epkBtn')
    check('2 stills in the press notes' in pg.inner_text('#epkText'), 'explains what goes in the EPK folder')
    pg.set_input_files('#epkFolder', str(folder)); pg.wait_for_timeout(200)
    check('1 file in the folder you chose' in pg.inner_text('#epkFolderNote'), 'reads the folder with the full-size stills')
    with pg.expect_download() as d:
        pg.click('#epkGo')
    import zipfile, shutil
    z = zipfile.ZipFile(d.value.path())
    names = z.namelist()
    porch = next(n for n in names if n.startswith('the-river-keeps-epk/stills/02-'))
    check(z.testzip() is None and 'the-river-keeps-epk/press-notes.html' in names and 'the-river-keeps-epk/press-notes.txt' in names and 'the-river-keeps-epk/stills/captions.csv' in names and z.read(porch) == big
          and 'the-river-keeps-epk/stills/read-me.txt' in names and 'Quietly devastating' in z.read('the-river-keeps-epk/press-notes.txt').decode(), 'downloads the EPK folder, with a still at full size %s' % names)
    check(pg.is_hidden('#epkDialog') and 'with 1 still at full size and 1 at the smaller size' in pg.inner_text('#toast'), 'closes the dialog and says what went in')
    shutil.rmtree(folder.parent)
    data = saved_project(pg, fake)
    pn = data['pressNotes']
    new = next(a for a in data['assets'] if a['id'] == pn['stillIds'][0])
    check(pn['stillIds'][1] == 'asset-still-porch' and any(a['id'] == 'asset-still-levee' for a in data['assets']), 'a still taken out of the press notes stays in the stills library')
    check(len(pn['stillIds']) == 2 and new['type'] == 'still' and new['photoCredit'] == 'Lena Ward' and new['data'].startswith('data:image/jpeg') and pn['hidden'] == ['aboutProduction']
          and pn['shortSynopsis'] == 'A town remembers its floods.' and pn['contacts'][1]['name'] == 'Jo Park', 'saves the press notes and stills')
    check([q['question'] for q in pn['qa']] == ['Why the river?', 'How long did you film?'] and pn['quotes'][0]['text'] == 'Quietly devastating.' and pn['quotes'][0]['outlet'] == 'Hammond Gazette' and pn['quotes'][0]['coverageId'] == 'coverage-gazette-1', 'saves the Q&A and quotes')
    priya = next(p for p in data['people'] if p['id'] == 'person-priya-nair')
    check(priya['bio'] == 'Priya Nair edits documentaries.' and [p for p in data['people'] if p['id'] != 'person-priya-nair'] == [p for p in original['people'] if p['id'] != 'person-priya-nair'], 'saves the bio with the person')
    check(data['credits'] == original['credits'] and data['festivals'] == original['festivals'], 'other data is unchanged')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_stills_library(browser, fake):
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'stills-library', fake)
    open_sample(pg, fake)
    porch = pg.inner_text('[data-id="asset-still-porch"]')
    check(pg.locator('#rows .row').count() == 2 and 'Daniel Okafor: No release' in porch and 'Waiting for approval' in porch and 'No photo credit' in porch, 'lists stills with release problems and approvals')
    check('Daniel Okafor' in pg.inner_text('#releases') and 'Ruth Hammond' not in pg.inner_text('#releases'), 'lists people pictured without a signed release')
    pg.click('[data-f="release"]')
    check(pg.locator('#rows .row').count() == 1, 'filters to release problems')
    pg.click('[data-f="all"]')
    pg.set_input_files('#stillInput', files=[{'name': 'crew.png', 'mimeType': 'image/png', 'buffer': TINY_PNG}])
    pg.wait_for_selector('#editor[open]')
    pg.fill('#f-caption', 'The crew on the levee'); pg.fill('#f-credit', 'Teo Ramirez'); pg.select_option('#f-kind', 'key art')
    pg.check('#f-people input[value="person-marcus-bell"]'); pg.select_option('#f-approval', 'approved'); pg.fill('#f-approvedBy', 'Ana Reyes'); pg.fill('#f-path', 'stills/crew-full.tif')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check(pg.locator('#rows .row').count() == 3 and 'Key art' in pg.inner_text('#rows') and 'Marcus Bell' in pg.inner_text('#releases'), 'adds a still with people pictured')
    pg.click('[data-edit="asset-still-porch"]')
    pg.select_option('#r-who', 'person-daniel-okafor'); pg.select_option('#r-status', 'signed'); pg.fill('#r-date', '2026-06-02'); pg.click('#relAddBtn')
    pg.select_option('#r-kind', 'property release'); pg.fill('#r-what', 'The Okafor porch'); pg.click('#relAddBtn')
    check(pg.locator('#relList li').count() == 2 and 'Model release: Daniel Okafor' in pg.inner_text('#relList') and 'Property release: The Okafor porch' in pg.inner_text('#relList'), 'adds model and property releases for one still')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    porch = pg.inner_text('[data-id="asset-still-porch"]')
    check('Daniel Okafor: Model release signed' in porch and 'Property release: The Okafor porch: Release not signed yet' in porch and 'Daniel Okafor' not in pg.inner_text('#releases'), 'a model release covers the person in that still, and a property release waits for its signature')
    folder = root / 'tests' / '.tmp-stills' / 'shoot-day-3'
    folder.mkdir(parents=True, exist_ok=True)
    for n in ['dawn.png', 'boat.png']: (folder / n).write_bytes(TINY_PNG)
    (folder / 'notes.txt').write_text('not a still')
    pg.set_input_files('#folderInput', str(folder)); pg.wait_for_timeout(500)
    check(pg.locator('#rows .row').count() == 5 and 'shoot-day-3/dawn.png' in pg.inner_text('#rows') and 'Added 2 stills with their full-size files' in pg.inner_text('#toast'), 'adds a folder of stills, keeping the path to each full-size file')
    pg.set_input_files('#folderInput', str(folder)); pg.wait_for_timeout(500)
    check(pg.locator('#rows .row').count() == 5 and '2 already in the library' in pg.inner_text('#toast'), 'skips stills already in the library')
    import shutil; shutil.rmtree(folder.parent)
    pg.click('[data-edit="asset-still-levee"]'); pg.click('#removeBtn'); pg.wait_for_timeout(200)
    check(pg.locator('#rows .row').count() == 4, 'removes a still')
    with pg.expect_download() as d:
        pg.click('#csvBtn')
    rows = list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
    check(rows[0][:3] == ['File', 'Kind', 'Caption'] and len(rows) == 5 and any('Daniel Okafor: Model release signed' in r[6] and 'The Okafor porch: Not signed yet' in r[6] for r in rows), 'exports the caption sheet')
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    check('Caption sheet' in pg.inner_text('#report') and 'Photo: Teo Ramirez' in pg.inner_text('#report'), 'prints the caption sheet')
    data = saved_project(pg, fake)
    new = next(a for a in data['assets'] if a.get('caption') == 'The crew on the levee')
    check(new['type'] == 'key art' and new['personIds'] == ['person-marcus-bell'] and new['approval'] == 'approved' and new['relativePath'] == 'stills/crew-full.tif'
          and not any(a['id'] == 'asset-still-levee' for a in data['assets']) and 'stillIds' not in data['pressNotes'], 'saves stills and takes a removed one out of the press notes')
    rel = [c for c in data['contracts'] if 'asset-still-porch' in c.get('stillIds', [])]
    dawn = next(a for a in data['assets'] if a.get('name') == 'dawn.png')
    check(len(rel) == 2 and rel[0]['type'] == 'model release' and rel[0]['personIds'] == ['person-daniel-okafor'] and rel[0]['status'] == 'signed' and rel[1]['type'] == 'property release' and rel[1]['status'] == 'pending'
          and dawn['relativePath'] == 'shoot-day-3/dawn.png' and dawn['fullWidth'] == 2, 'saves still releases and the full-size path')
    check(data['people'] == original['people'] and data['contracts'][:len(original['contracts'])] == original['contracts'], 'other data is unchanged')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_cant_run_and_side_panel(browser, fake):
    # A preview that doesn't run scripts, and a browser that is too old, say so instead of showing a dead page.
    for name in ('discussion-guide', 'expense-log', 'archive-log'):
        ctx, pg, errs = new_page(browser, name, fake, java_script_enabled=False)
        check(pg.is_visible('#cantRun') and not pg.is_visible('.page'), '%s: says to open it in a browser when scripts are off' % name)
        ctx.close()
        ctx, pg, errs = new_page(browser, name, fake, 'window.structuredClone = undefined;')
        check(pg.is_visible('#cantRun') and 'too old' in pg.inner_text('#cantRunTitle'), '%s: says when the browser is too old' % name)
        ctx.close()
        ctx, pg, errs = new_page(browser, name, fake)
        check(not pg.is_visible('#cantRun') and pg.is_visible('.page') and not errs, '%s: shows the tool in a current browser' % name)
        ctx.close()
    # A side panel taller than the window can still be scrolled to its last control.
    for name in ('budget', 'budget-to-actuals', 'cash-flow', 'chain-of-title', 'contract-archive'):
        ctx, pg, errs = new_page(browser, name, fake, viewport={'width': 1280, 'height': 800})
        open_sample(pg, fake)
        lost = pg.evaluate("""() => [...document.querySelectorAll('.side button, .side a[href], .side input, .side select')].filter(e => {
          if (!e.offsetParent) return false;
          scrollTo(0, 0); e.scrollIntoView({ block: 'nearest' });
          const r = e.getBoundingClientRect(); return r.height > 0 && (r.bottom <= 0 || r.top >= innerHeight);
        }).map(e => e.id || e.textContent.trim())""")
        check(not lost, '%s: every control in the side panel can be scrolled to %s' % (name, lost or ''))
        ctx.close()

def test_small_screen_fixes(browser, fake):
    # Long export buttons wrap on a 320px screen, and the kit's language menu matches the other menus in dark mode.
    ctx, pg, errs = new_page(browser, 'paper-edit', fake, viewport={'width': 320, 'height': 700})
    open_sample(pg, fake)
    over = pg.evaluate('document.documentElement.scrollWidth - document.documentElement.clientWidth')
    check(over <= 1, 'the paper edit doesn\'t scroll sideways at 320px (%spx)' % over)
    ctx.close()
    # The budget's one column grew to fit the Add account button, so the page scrolled sideways.
    for loaded in (False, True):
        ctx, pg, errs = new_page(browser, 'budget', fake, viewport={'width': 320, 'height': 700})
        if loaded:
            open_sample(pg, fake)
        over = pg.evaluate('document.documentElement.scrollWidth - document.documentElement.clientWidth')
        check(over <= 1, 'the budget doesn\'t scroll sideways at 320px, %s (%spx)' % ('with the sample' if loaded else 'empty', over))
        ctx.close()
    ctx, pg, errs = new_page(browser, 'screening-kit', fake, color_scheme='dark')
    open_sample(pg, fake)
    a, b = pg.evaluate("['kitLang', 'hostSel'].map(id => { const s = getComputedStyle(document.getElementById(id)); return s.backgroundColor + ' ' + s.color; })")
    check(a == b, 'the language menu has the same colors as the host menu in dark mode (%s, %s)' % (a, b))
    ctx.close()


def test_charts(browser, fake):
    # Charts in the impact report and comps side by side, each with its numbers as a table.
    ctx, pg, errs = new_page(browser, 'impact-report', fake)
    open_sample(pg, fake)
    fig = pg.locator('#charts figure').first
    check(fig.locator('figcaption').inner_text() == 'Results against their targets' and 'People at community screenings' in fig.locator('table').inner_text() and '140 people' in fig.inner_text()
          and fig.locator('.oft-chart-bars').get_attribute('aria-hidden') == 'true', 'charts the results against their targets, with a table of the numbers')
    w = pg.evaluate("parseFloat(document.querySelector('#charts .oft-chart-row .f').style.width)")
    check(abs(w - 28) < 0.5, 'the bar is as long as the result against the target (%s%%)' % w)
    pg.locator('[data-result="indicator-comments"]').fill('250'); pg.locator('[data-result="indicator-comments"]').dispatch_event('change'); pg.wait_for_timeout(150)
    check('Public comments on the levee plan' in pg.inner_text('#charts') and pg.locator('#charts .oft-chart-row .f.met').count() == 1, 'a result that meets its target shows as met')
    pg.click('#printBtn'); pg.wait_for_timeout(150)
    check('Results against their targets' in pg.inner_text('#report'), 'the charts print with the report')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

    ctx, pg, errs = new_page(browser, 'comps-tracker', fake)
    open_sample(pg, fake)
    pg.click('#compareBtn')
    heads = pg.locator('#cmpTable thead th').all_inner_texts()
    check(pg.is_visible('#compareDialog') and heads[1:] == ['Backwater Hymnal', 'The Seawall Years'], 'compares the comps in the pitch side by side (%s)' % heads)
    caps = pg.locator('#cmpCharts figcaption').all_inner_texts()
    check('Reported sale' in caps and 'Runtime' in caps and '$350,000' in pg.inner_text('#cmpCharts'), 'charts the figures as reported (%s)' % caps)
    pg.locator('#cmpPick input').nth(2).check()
    check(pg.locator('#cmpTable thead th').count() == 4, 'another comp can be added to the comparison')
    pg.set_viewport_size({'width': 375, 'height': 800}); pg.wait_for_timeout(100)
    check(pg.evaluate('document.documentElement.scrollWidth') <= 375, 'the comparison fits at phone width, scrolling inside the table')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()


def test_month_views(browser, fake):
    # Month grids in the awards and social calendars and the festival strategy map, by keyboard and at phone width.
    for tool, sel in [('awards-social', '#views [data-v=month]'), ('festival-strategy', '#views [data-v=month]')]:
        ctx, pg, errs = new_page(browser, tool, fake)
        pg.clock.set_fixed_time('2026-11-01T09:00:00')  # the month it opens on depends on today
        open_sample(pg, fake)
        pg.click(sel)
        check(pg.is_visible('#monthView') and pg.is_hidden('#rows' if tool == 'festival-strategy' else '#agenda') and pg.locator('#monthView .oft-cal-day').count() >= 28, '%s: shows a month grid' % tool)
        start = pg.inner_text('#monthView h3')
        pg.focus('#monthView [data-month="1"]'); pg.keyboard.press('Enter')
        check(pg.inner_text('#monthView h3') != start and pg.evaluate("document.activeElement.dataset.month") == '1', '%s: moves to the next month by keyboard, keeping focus' % tool)
        for _ in range(36):
            if pg.locator('#monthView .oft-cal-day button').count():
                break
            pg.click('#monthView [data-month="1"]')
        item = pg.locator('#monthView .oft-cal-day button').first
        check(item.count() == 1, '%s: dates show on their day' % tool)
        item.focus(); pg.keyboard.press('Enter'); pg.wait_for_timeout(150)
        check(pg.locator('dialog[open]').count() == 1, '%s: an item opens its editor' % tool)
        pg.keyboard.press('Escape')
        pg.set_viewport_size({'width': 375, 'height': 800}); pg.wait_for_timeout(100)
        check(pg.evaluate('document.documentElement.scrollWidth') <= 375 and pg.locator('#monthView .oft-cal-day.empty').first.is_hidden() and pg.locator('#monthView .oft-cal-day:not(.empty):not(.out) .long').first.is_visible(),
              '%s: at phone width the month is a list of the days with something on them' % tool)
        check(not errs, '%s: no page errors %s' % (tool, errs))
        ctx.close()


def test_awards_social(browser, fake):
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'awards-social', fake)
    pg.clock.set_fixed_time('2026-11-01T09:00:00')  # suggested posts are only for festivals still to come
    open_sample(pg, fake)
    ag = pg.inner_text('#agenda')
    check('Entry deadline: Riverbend Documentary Awards' in ag and 'Screening: Prairie Docs' in ag and 'premieres at Prairie Docs' in ag, 'puts awards, festivals and posts on one calendar')
    aw = pg.inner_text('#awards')
    check('inside the eligibility window' in aw and 'outside the eligibility window' in aw, 'checks eligibility windows against the first screening')
    sug = pg.locator('#suggest li').count()
    check(sug >= 3 and 'One week until' in pg.inner_text('#suggest') and 'is screening at Prairie Docs' not in pg.inner_text('#suggest'), 'suggests posts around accepted festivals, leaving out ones already added')
    before = pg.locator('#agenda [data-post]').count()
    pg.click('#suggestBtn'); pg.wait_for_timeout(200)
    check(pg.locator('#agenda [data-post]').count() == before + sug and pg.is_hidden('#suggestBtn'), 'adds the suggestions as drafts')
    pg.click('#addBtn'); pg.fill('#a-name', 'Northern Docs Prize'); pg.fill('#a-from', '2027-06-01'); pg.fill('#a-to', '2027-01-01')
    pg.click('#editorSubmit'); pg.wait_for_timeout(100)
    check(pg.is_visible('#editor'), 'a window that ends before it starts is refused')
    pg.fill('#a-to', '2027-12-31'); pg.fill('#a-deadline', '2027-08-01'); pg.fill('#a-fee', '40')
    pg.fill('#a-minMin', '40'); pg.fill('#a-runDays', '7'); pg.fill('#a-runCities', 'Prairie City, Northfield'); pg.check('#a-festWin'); pg.check('#a-noTv')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    nd = pg.inner_text('#awards li:has-text("Northern Docs Prize")')
    check('Northern Docs Prize' in pg.inner_text('#awards') and 'outside' in nd, 'adds an award and checks it')
    check('Running time 85 minutes: long enough' in nd and 'No theatrical run of 7 days in Prairie City, Northfield in the bookings, and no festival win' in nd and 'Riverside Streaming (fictional) starts Jun 1, 2026, before it qualifies' in nd, "checks the award's rules against the running time, bookings and deals %s" % nd)
    with pg.expect_download() as d:
        pg.click('#listSaveBtn')
    shared = json.loads(open(d.value.path(), encoding='utf-8').read())
    ndl = next(x for x in shared['items'] if x['name'] == 'Northern Docs Prize')
    check(shared['kind'] == 'awards' and ndl['rulesCheck']['runDays'] == 7 and ndl['usualDeadline'] == '08-01' and 'status' not in ndl, 'saves an award list with the rules')
    pg.click('#postBtn'); pg.fill('#p-date', '2027-03-01'); pg.fill('#p-text', 'Trailer out now'); pg.fill('#p-platform', 'Newsletter'); pg.click('#postSubmit'); pg.wait_for_timeout(200)
    pg.click('[data-f="post"]')
    check('Trailer out now' in pg.inner_text('#agenda') and 'Entry deadline' not in pg.inner_text('#agenda'), 'filters the calendar')
    pg.click('[data-f="all"]')
    with pg.expect_download() as d:
        pg.click('#icsBtn')
    ics = open(d.value.path(), encoding='utf-8', newline='').read()
    check(ics.startswith('BEGIN:VCALENDAR') and 'SUMMARY:Trailer out now' in ics and 'DTSTART;VALUE=DATE:20270901' in ics and '\r\n' in ics, 'exports a calendar file')
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    check('Northern Docs Prize' in pg.inner_text('#report') and 'Trailer out now' in pg.inner_text('#report'), 'prints the calendar and awards')
    data = saved_project(pg, fake)
    aw = next(a for a in data['awards'] if a['name'] == 'Northern Docs Prize')
    check(aw['fee'] == 40 and aw['windowEnd'] == '2027-12-31' and len(data['socialPosts']) == 2 + sug and any(p.get('eventKey') == 'festival:festival-prairie:week' for p in data['socialPosts']), 'saves awards and posts')
    check(data['festivals'] == original['festivals'] and data['project'] == original['project'], 'other data is unchanged')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_rights_matrix(browser, fake):
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'rights-matrix', fake)
    open_sample(pg, fake)
    pg.fill('#asOf', '2027-03-15'); pg.locator('#asOf').dispatch_event('change'); pg.wait_for_timeout(100)
    us = pg.inner_text('#grid tbody tr:has-text("United States")')
    check('Sold' in us and 'Riverside Streaming' in us and 'Available' in us, 'shows sold and available rights by territory and media')
    check('On hold' in pg.inner_text('#grid tbody tr:has-text("Canada")') and pg.locator('.cell.c-clash').count() == 1, 'shows a right on hold, and marks the overlap')
    check(pg.locator('#grid tbody tr').filter(has_text='Airline').count() == 0 and pg.locator('#grid tbody tr').count() == 10 and pg.locator('#grid .cell:has-text("Skyway")').count() == 10, 'a worldwide deal covers every territory')
    check('Riverside Streaming (fictional) and Northbound Media (fictional)' in pg.inner_text('#clashes') and 'Riverside Streaming' in pg.inner_text('#reverts'), 'lists overlaps and rights reverting soon')
    pg.click('#addBtn'); pg.fill('#f-licensee', 'Harbor Educational'); pg.check('#f-terr input[value="Canada"]'); pg.fill('#f-terrOther', 'Ireland')
    pg.check('#f-media input[value="educational"]'); pg.select_option('#f-status', 'signed'); pg.fill('#f-start', '2027-01-01'); pg.fill('#f-end', '2026-01-01')
    pg.click('#editorSubmit'); pg.wait_for_timeout(100)
    check(pg.is_visible('#editor'), 'a term that ends before it starts is refused')
    pg.fill('#f-end', '2029-12-31'); pg.uncheck('#f-excl'); pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check(pg.locator('#grid tbody tr:has-text("Ireland")').count() == 1 and 'Harbor Educational' in pg.inner_text('#grid tbody tr:has-text("Ireland")'), 'adds a deal and its territory to the grid')
    with pg.expect_download() as d:
        pg.click('#csvBtn')
    rows = list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
    check(rows[0] == ['Territory', 'Media', 'Status', 'Held by', 'Until', 'Overlap'] and len(rows) == 11 * 9 + 1 and ['United States', 'Subscription streaming', 'Sold'] == rows[5][:3] and rows[5][5] == 'Yes', 'CSV has a row for each territory and media')
    pg.click('#addBtn'); pg.fill('#f-licensee', 'Fleuve Films'); pg.fill('#f-terrOther', 'Canada: French-speaking'); pg.check('#f-media input[value="theatrical"]')
    pg.select_option('#f-status', 'signed'); pg.fill('#f-start', '2027-01-01'); pg.fill('#f-end', '2028-12-31'); pg.fill('#f-lang', 'French')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    names = [t.split('\n')[0] for t in pg.locator('#grid tbody th').all_inner_texts()]
    ca = pg.locator('#grid tbody tr').filter(has=pg.locator('th', has_text=re.compile('^Canada$')))
    check(names.index('Canada: French-speaking') == names.index('Canada') + 1 and 'Part sold' in ca.inner_text() and 'Sold' in pg.inner_text('#grid tbody tr:has-text("Canada: French-speaking")'), 'shows part of a territory under it, and the territory as part sold')
    check('French only' in pg.inner_text('[data-id]:has-text("Fleuve Films")'), 'shows the languages a deal covers')
    pg.click('#addBtn'); pg.fill('#f-licensee', 'Prairie Theatrical'); pg.check('#f-terr input[value="United States"]'); pg.check('#f-media input[value="theatrical"]')
    pg.select_option('#f-status', 'signed'); pg.fill('#f-start', '2027-02-01'); pg.fill('#f-end', '2027-12-31')
    pg.click('#hbAdd'); pg.select_option('#hb-m-0', 'avod'); pg.fill('#hb-u-0', '2027-06-30')
    pg.click('#hbAdd'); pg.select_option('#hb-m-1', 'svod'); pg.fill('#hb-u-1', '2027-06-30')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    us = pg.inner_text('#grid tbody tr:has-text("United States")')
    check('Held back' in us and 'Until Jun 30, 2027, for Prairie Theatrical' in us, 'shows media held back by another deal')
    check("Riverside Streaming (fictional) starts before Prairie Theatrical's holdback ends" in pg.inner_text('#clashes') and "Starts during another deal's holdback" in pg.inner_text('[data-id]:has-text("Riverside Streaming")'), 'flags a deal that starts during a holdback')
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    check('Rights availability' in pg.inner_text('#report') and 'Harbor Educational' in pg.inner_text('#report'), 'prints the grid')
    data = saved_project(pg, fake)
    h = next(c for c in data['contracts'] if c.get('licensee') == 'Harbor Educational')
    check(h['type'] == 'distribution' and h['territories'] == ['Canada', 'Ireland'] and h['mediaRights'] == ['educational'] and h['exclusive'] is False and h['status'] == 'signed', 'saves the deal')
    fl = next(c for c in data['contracts'] if c.get('licensee') == 'Fleuve Films'); pt = next(c for c in data['contracts'] if c.get('licensee') == 'Prairie Theatrical')
    check(fl['languages'] == ['French'] and fl['territories'] == ['Canada: French-speaking'] and pt['holdbacks'] == [{'media': 'avod', 'until': '2027-06-30'}, {'media': 'svod', 'until': '2027-06-30'}], 'saves languages, parts of territories and holdbacks')
    check([c for c in data['contracts'] if c['id'] not in (h['id'], fl['id'], pt['id'])] == original['contracts'], 'other contracts are unchanged')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_deliverables(browser, fake):
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'deliverables', fake)
    open_sample(pg, fake)
    check(pg.input_value('#deliverTo') == 'Riverside Streaming (fictional)' and 'Delivered' in pg.inner_text('[data-key="master"]') and 'Not needed' in pg.inner_text('[data-key="dcp"]'), 'shows who it is for and each status')
    check('Latest QC report: failed' in pg.inner_text('[data-key="qc"]') and '1 approved still' in pg.inner_text('[data-key="stills"]') and 'Platform tile artwork' in pg.inner_text('#sections'), 'shows what the project has, and your own items')
    pg.click('[data-edit="cue"]')
    check('music cue sheet' in pg.inner_text('#fromNote') and pg.is_disabled('#f-section') and pg.is_hidden('#deleteBtn'), 'links a built-in item to its tool')
    pg.select_option('#f-status', 'accepted'); pg.fill('#f-owner', 'Sam Okafor'); pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    pg.click('#addBtn'); pg.fill('#f-title', 'Lab access letter'); pg.select_option('#f-section', 'legal'); pg.fill('#f-due', '2000-01-01'); pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check('Lab access letter' in pg.inner_text('#late') and 'Overdue' in pg.inner_text('#sections'), 'adds an item and flags it overdue')
    pg.click('[data-edit="deliverable-poster"]'); pg.click('#deleteBtn'); pg.wait_for_timeout(200)
    check('Platform tile artwork' not in pg.inner_text('#sections'), 'deletes your own item')
    pg.click('#schedBtn'); pg.fill('#oftSchedName', 'Skyway Streaming')
    pg.fill('#oftSchedText', '• ProRes 4444 XQ master\n• Audio description track, 5.1\n• Lab access letter\n• Forced narrative subtitles\n')
    pg.click('#oftSchedAdd'); pg.wait_for_timeout(200)
    check(pg.locator('#sections h3:has-text("Sound") + ol .nm:has-text("Audio description track")').count() == 1 and pg.locator('#sections h3:has-text("Captions") + ol .nm:has-text("Forced narrative subtitles")').count() == 1
          and "On Skyway Streaming's schedule" in pg.inner_text('#sections') and pg.locator('#sections .nm:has-text("Lab access letter")').count() == 1, "adds a distributor's delivery schedule, sorted into sections")
    with pg.expect_download() as d:
        pg.click('#listSaveBtn')
    shared = json.loads(open(d.value.path(), encoding='utf-8').read())
    check(shared['kind'] == 'delivery-schedule' and len(shared['items']) == 4 and shared['items'][-1]['schedule'] == 'Skyway Streaming', 'saves your deliverables as a list')
    with pg.expect_download() as d:
        pg.click('#csvBtn')
    rows = list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
    check(rows[0][:3] == ['Section', 'Deliverable', 'Status'] and len(rows) == 28 and rows[0][-1] == "Distributor's schedule", 'CSV lists every item')
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    r = pg.inner_text('#report')
    check('Deliverables' in r and 'Lab access letter' in r and 'Digital cinema package' not in r, 'prints the checklist without items not needed')
    data = saved_project(pg, fake)
    it = {x['key']: x for x in data['deliverables']['items']}
    check(it['cue']['status'] == 'accepted' and it['cue']['owner'] == 'Sam Okafor' and 'deliverable-poster' not in it and any(x.get('title') == 'Lab access letter' and x['custom'] for x in it.values()), 'saves the checklist')
    check(data['contracts'] == original['contracts'] and data['assets'] == original['assets'], 'other data is unchanged')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_qc_tracker(browser, fake):
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'qc-tracker', fake)
    open_sample(pg, fake)
    rows = pg.locator('#rows .row').all_inner_texts()
    check(len(rows) == 4 and rows[0].startswith('00:58:02:15') and 'Fixed in v2 master' in pg.inner_text('[data-id="qc-1"]'), 'lists issues in timecode order with the version they were fixed in')
    check('2 open issues' in pg.inner_text('#count'), 'counts open and disputed issues')
    pg.select_option('#ownerSel', 'mixer')
    check(pg.inner_text('#fixSum li >> nth=0').endswith('1'), 'filters the fix list by who fixes it')
    pg.click('[data-edit="qc-2"]'); pg.select_option('#f-fixedIn', 'master-v2'); pg.select_option('#f-fix', 'fixed'); pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    pg.fill('#v-name', 'v3 master'); pg.fill('#v-date', '2026-11-10'); pg.click('#versionBtn'); pg.wait_for_timeout(100)
    pg.click('#reportBtn'); pg.select_option('#r-version', label='v3 master'); pg.fill('#r-vendor', 'Clearframe QC'); pg.select_option('#r-result', 'fail'); pg.click('#reportSubmit'); pg.wait_for_timeout(200)
    check(pg.locator('#rows .row').count() == 0 and 'v3 master' in pg.inner_text('#reportSel'), 'adds a report for a new version')
    pg.click('#addBtn'); pg.fill('#f-tc', '1:2'); pg.fill('#f-desc', 'Hit in the left surround'); pg.click('#editorSubmit'); pg.wait_for_timeout(100)
    check(pg.is_visible('#editor'), 'a timecode in the wrong form is refused')
    pg.fill('#f-tc', '01:30:00:10'); pg.select_option('#f-sev', 'major'); pg.select_option('#f-area', 'sound'); pg.select_option('#f-owner', 'mixer'); pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    r = pg.inner_text('#report')
    check('QC fix list: Mixer' in r and 'Hit in the left surround' in r and 'Dialogue peaks' not in r and 'Dead pixel' not in r, 'prints the open fixes for one person')
    with pg.expect_download() as d:
        pg.click('#csvBtn')
    rows = list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
    check(rows[0][:4] == ['Report', 'Version', 'Result', 'Timecode'] and len(rows) == 6, 'CSV lists every issue')
    data = saved_project(pg, fake)
    q = data['qc']
    new = q['reports'][-1]
    check(len(q['versions']) == 3 and new['issues'][0]['tc'] == '01:30:00:10' and new['versionId'] == q['versions'][2]['id'] and q['reports'][0]['issues'][1]['fix'] == 'fixed', 'saves versions, reports and fixes')
    check(data['assets'] == original['assets'], 'other data is unchanged')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_waterfall(browser, fake):
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'waterfall', fake)
    open_sample(pg, fake)
    check(pg.locator('#rows .row').count() == 6 and 'Actual revenue to date: $55,500.00' in pg.inner_text('#scenSel'), 'lists tiers and offers actual revenue as a scenario')
    pg.select_option('#scenSel', label='High: $400,000.00')
    check('$237,500.00' in pg.inner_text('#parties') and '$57,500.00' in pg.inner_text('#results'), 'runs a scenario down the tiers')
    pg.select_option('#scenSel', label='Low: $120,000.00')
    check('$68,000.00 still owed' in pg.inner_text('[data-id="tier-recoup"]') and '$264,706.00' in pg.inner_text('#breakeven'), 'shows what is still owed and the break-even point')
    pg.fill('#scenGross', '1000000')
    check('$1,000,000.00' in pg.inner_text('#results'), 'tries any amount')
    pg.click('#scenAdd'); pg.wait_for_timeout(100)
    pg.click('[data-down="0"]'); pg.wait_for_timeout(100)
    check(pg.locator('#rows .row').first.get_attribute('data-id') == 'tier-sales-expenses', 'reorders tiers')
    pg.click('[data-edit="tier-profits"]'); pg.fill('#sp-s-1', '40')
    check('90%' in pg.inner_text('#splitSum'), 'adds up the split shares')
    pg.fill('#sp-s-1', '50'); pg.click('#editorSubmit'); pg.wait_for_timeout(100)
    pg.click('#addBtn'); pg.fill('#f-name', 'Composer bonus'); pg.select_option('#f-kind', 'percent'); pg.fill('#f-pct', '150'); pg.click('#editorSubmit'); pg.wait_for_timeout(100)
    check(pg.is_visible('#editor'), 'a percentage over 100 is refused')
    pg.fill('#f-pct', '5'); pg.fill('#f-party', 'Mira Castellanos'); pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check('A split takes everything left' in pg.inner_text('#rows'), 'warns when a tier comes after the split')
    with pg.expect_download() as d:
        pg.click('#csvBtn')
    rows = list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
    check(rows[0] == ['Scenario', 'Gross receipts', 'Tier', 'Paid to', 'Paid', 'Still owed'] and any(r[0] == 'Actual revenue to date' for r in rows), 'CSV has every scenario')
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    check('Recoupment waterfall' in pg.inner_text('#report') and 'By party' in pg.inner_text('#report'), 'prints the summary')
    data = saved_project(pg, fake)
    w = data['waterfall']
    check(len(w['tiers']) == 7 and w['tiers'][0]['id'] == 'tier-sales-expenses' and w['tiers'][-1]['percent'] == 5 and len(w['scenarios']) == 3 and w['scenarios'][2]['gross'] == 1000000, 'saves tiers and scenarios')
    check(data['revenueStatements'] == original['revenueStatements'], 'other data is unchanged')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_revenue_tracker(browser, fake):
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'revenue-tracker', fake, fixed_today('2026-11-08'))
    open_sample(pg, fake)
    check('Set the terms below' in pg.inner_text('#audit'), 'nothing to flag until the deal terms are set')
    pg.select_option('#t-deal', 'contract-dist-riverside-streaming')
    for sel, v in [('#t-fee', '20'), ('#t-cap', '5000'), ('#t-report', '30'), ('#t-pay', '15')]:
        pg.fill(sel, v); pg.locator(sel).dispatch_event('change')
    pg.wait_for_timeout(100)
    au = pg.inner_text('#audit')
    check("Their fee is $13,000.00, 25% of gross; the deal allows 20%, $10,400.00. That's $2,600.00 too much" in au and 'The statement came 1 day late' in au and 'Paid' not in au and pg.inner_text('#auditCount') == '2', 'checks a statement against the deal terms')
    check('too much' in pg.inner_text('[data-id="statement-riverside-q3"]'), 'flags the statement itself')
    check(pg.locator('#rows .row').count() == 2 and '$35,000.00' in pg.inner_text('[data-id="statement-riverside-q3"]'), 'works out what is due from gross, fees and expenses')
    t = pg.inner_text('#totals')
    check('$55,500.00' in t and '$38,500.00' in t, 'totals gross and what is due')
    pg.select_option('#bySel', 'territory')
    check('Worldwide' in pg.inner_text('#by') and 'United States' in pg.inner_text('#by'), 'groups by territory')
    pg.click('#addBtn'); pg.click('#editorSubmit'); pg.wait_for_timeout(100)
    check(pg.is_visible('#editor'), 'a statement needs a source')
    pg.select_option('#f-deal', 'contract-dist-riverside-streaming'); pg.fill('#f-from', '2026-10-01'); pg.fill('#f-to', '2026-12-31'); pg.select_option('#f-media', 'tvod')
    pg.fill('#f-gross', '10000'); pg.fill('#f-fees', '2500'); pg.fill('#f-exp', '1500'); pg.select_option('#f-media', 'free-tv'); pg.fill('#f-net', '7000')
    check('$6,000.00' in pg.inner_text('#netHint'), 'shows gross less fees and expenses')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check('differs from gross less fees and expenses' in pg.inner_text('#rows') and 'Riverside Streaming' in pg.inner_text('#unpaid'), 'flags a statement that does not add up, and lists it as unpaid')
    au = pg.inner_text('#audit')
    check("Free TV isn't in the deal's media" in au and 'over the $5,000.00 cap by $500.00' in au and "That's $500.00 too much" in au, 'checks media, the expense cap across statements and the fee on a new statement')
    pg.select_option('#bySel', 'quarter')
    check('2026 Q4' in pg.inner_text('#by'), 'groups by quarter')
    pg.click('#addBtn'); pg.fill('#f-source', 'Nordlys Distribution (fictional)'); pg.fill('#f-date', '2026-11-01'); pg.fill('#f-gross', '20000'); pg.fill('#f-cur', 'EUR'); pg.locator('#f-cur').dispatch_event('input')
    check("There's no exchange rate for EUR yet" in pg.inner_text('#curHint'), 'says when a currency has no rate yet')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check('€20,000.00' in pg.inner_text('#rows') and 'No exchange rate for EUR yet' in pg.inner_text('#rows'), 'shows a statement in its own currency')
    pg.click('#oftRatesBtn'); pg.fill('#oftRateRows .oft-rate-cur', 'EUR'); pg.fill('#oftRateRows .oft-rate-val', '1.1'); pg.click('#oftRatesForm button[type="submit"]'); pg.wait_for_timeout(200)
    t = pg.inner_text('#totals')
    check('$87,500.00' in t and '1 EUR = 1.1 USD' in pg.inner_text('#oftRatesNote') and '$22,000.00' in pg.inner_text('#rows'), 'converts it into the totals at the rate you set, and says which rate')
    with pg.expect_download() as d:
        pg.click('#csvBtn')
    rows = list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
    check(rows[0][0] == 'Source' and len(rows) == 5 and rows[0][-2:] == ['Currency', 'Due to you in the project currency'] and any(r[0] == 'Nordlys Distribution (fictional)' and r[-2:] == ['EUR', '22000'] for r in rows), 'CSV lists every statement, with its currency and the converted amount')
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    check('By territory' in pg.inner_text('#report'), 'prints the statements and totals')
    data = saved_project(pg, fake)
    s = next(x for x in data['revenueStatements'] if x['id'] not in ('statement-riverside-q3', 'statement-skyway-1') and x.get('contractId'))
    check(next(x for x in data['revenueStatements'] if x.get('source', '').startswith('Nordlys'))['currency'] == 'EUR' and data['project']['exchangeRates'] == [{'currency': 'EUR', 'rate': 1.1}], 'saves the currency and the rate')
    check(s['contractId'] == 'contract-dist-riverside-streaming' and s['gross'] == 10000 and s['net'] == 7000 and s['expenses'] == 1500, 'saves the statement')
    rs = next(c for c in data['contracts'] if c['id'] == 'contract-dist-riverside-streaming')
    check(rs['revenueTerms'] == {'feePercent': 20, 'expenseCap': 5000, 'reportingDays': 30, 'paymentDays': 15}, 'saves the deal terms on the deal')
    check([{k: v for k, v in c.items() if k != 'revenueTerms'} for c in data['contracts']] == original['contracts'], 'other data is unchanged')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_bookings(browser, fake):
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'bookings', fake)
    open_sample(pg, fake)
    check(pg.locator('#rows .row').count() == 3 and 'Box office split 35%' in pg.inner_text('[data-id="booking-prairie-cinema"]') and 'To send: Blu-ray, Discussion guide' in pg.inner_text('[data-id="booking-riverside-library"]'), 'lists bookings with terms and materials to send')
    t = pg.inner_text('#totals')
    check('$450.00' in t and '$250.00' in t and '$700.00' in t, 'totals fees paid and invoiced')
    pg.click('[data-f="educational"]')
    check(pg.locator('#rows .row').count() == 1, 'filters by kind')
    pg.click('#addBtn')
    check(pg.input_value('#f-kind') == 'educational', 'a new booking starts in the kind you are looking at')
    pg.fill('#f-venue', 'Valley College'); pg.select_option('#f-license', 'one-year'); pg.fill('#f-fee', '300'); pg.fill('#f-start', '2027-01-15'); pg.fill('#f-end', '2026-01-15')
    pg.click('#editorSubmit'); pg.wait_for_timeout(100)
    check(pg.is_visible('#editor'), 'an end before the start is refused')
    pg.fill('#f-end', '2028-01-14'); pg.fill('[data-sent="file"]', '2027-01-10'); pg.locator('[data-sent="file"]').dispatch_event('change'); pg.fill('#f-paid', '2027-01-20')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check(pg.locator('#rows .row').count() == 2 and 'Materials sent' in pg.inner_text('#rows'), 'adds a booking with materials sent')
    pg.click('[data-f="all"]'); pg.select_option('#perSel', 'year')
    check('2027' in pg.inner_text('#periods') and '2026' in pg.inner_text('#periods'), 'totals by year')
    with pg.expect_download() as d:
        pg.click('#csvBtn')
    rows = list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
    check(rows[0][0] == 'Venue or institution' and len(rows) == 5, 'CSV lists every booking')
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    check('Valley College' in pg.inner_text('#report'), 'prints the bookings')
    pg.click('[data-edit="booking-prairie-cinema"]')
    check(pg.is_visible('#boGroup') and pg.is_visible('#boPrintBtn'), 'a split deal shows the box office')
    pg.click('#boAdd'); pg.fill('#bo-d-0', '2027-03-20'); pg.fill('#bo-a-0', '120'); pg.fill('#bo-g-0', '1200')
    pg.click('#boAdd'); pg.fill('#bo-d-1', '2027-03-21'); pg.fill('#bo-a-1', '80'); pg.fill('#bo-g-1', '800'); pg.fill('#f-boTax', '200')
    check('$630.00: 35% of $1,800.00 net, from $2,000.00 gross and 200 admissions' in pg.inner_text('#boShare'), 'works out your share of the box office')
    pg.fill('#f-invPay', 'Bank transfer to Lowwater Films (fictional)')
    pg.click('#invoiceBtn'); pg.wait_for_timeout(200)
    r = pg.inner_text('#report')
    check('Invoice' in r and 'INV-' in r and 'Prairie Cinema (fictional)' in r and 'Total due' in r and '$630.00' in r and 'Box office report' in r and 'The venue keeps' in r and 'Bank transfer to Lowwater Films' in r and 'Valley College' not in r, 'prints an invoice with the box office report for a split deal')
    pg.click('[data-edit="booking-prairie-cinema"]'); pg.click('#boPrintBtn'); pg.wait_for_timeout(200)
    r = pg.inner_text('#report')
    check('Box office report' in r and 'Invoice' not in r and '$1,170.00' in r, 'prints the box office report on its own')
    pg.click('[data-edit="booking-riverside-library"]')
    check(pg.is_hidden('#boGroup') and pg.input_value('#f-invPay') == 'Bank transfer to Lowwater Films (fictional)', 'fills in how to pay from the last invoice')
    pg.click('#editorCancel')
    data = saved_project(pg, fake)
    pc = next(x for x in data['bookings'] if x['id'] == 'booking-prairie-cinema')
    check(pc['invoiceNumber'].startswith('INV-') and pc['payment'] == 'invoiced' and len(pc['boxOffice']) == 2 and pc['boxOffice'][0]['gross'] == 1200 and pc['boxOfficeTaxes'] == 200 and pc['invoiceDue'] and pc['invoicePayment'].startswith('Bank transfer'), 'saves the box office and the invoice')
    b = next(x for x in data['bookings'] if x['venue'] == 'Valley College')
    check(b['payment'] == 'paid' and b['materialsNeeded'] == ['file'] and b['materials'] == {'file': '2027-01-10'} and b['fee'] == 300 and b['kind'] == 'educational', 'saves the booking, marking it paid when it has a paid date')
    check(data['screenings'] == original['screenings'], 'other data is unchanged')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_theory_of_change(browser, fake):
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'theory-of-change', fake)
    open_sample(pg, fake)
    check(pg.input_value('#goal').startswith('Riverside residents') and pg.locator('#map .tbox').count() == 7 and 'People at community screenings: 500 people' in pg.inner_text('#map'), 'lays out the goal, columns and indicators')
    check("No indicator yet for: The levee plan reflects residents' comments" in pg.inner_text('#gaps') and 'No activity leads to' in pg.inner_text('#gaps'), 'flags gaps')
    pg.wait_for_timeout(100)
    check(pg.locator('#arrows g path').count() == 2, 'draws an arrow from each activity to the outcome it leads to')
    pg.click('#drawBtn'); pg.click('#map [data-edit="outcome-meetings"]')
    check(pg.get_attribute('#drawBtn', 'aria-pressed') == 'true' and 'Now pick the outcome' in pg.inner_text('#drawNote') and pg.get_attribute('#map [data-edit="outcome-meetings"]', 'aria-pressed') == 'true', 'starts an arrow at the box picked')
    pg.click('#map [data-edit="outcome-aware"]')
    check('same or a later column' in pg.inner_text('#toast') and pg.locator('#arrows g path').count() == 2, "won't draw an arrow back to an earlier column")
    pg.click('#map [data-edit="outcome-plan"]'); pg.wait_for_timeout(100)
    check(pg.locator('#arrows g path').count() == 3 and 'Leads to: The levee plan' in pg.inner_text('#map [data-edit="outcome-meetings"]'), 'draws an arrow between two outcomes')
    pg.click('#drawBtn')
    pg.click('#map [data-edit="outcome-meetings"]'); pg.fill('#f-assume', 'The board holds open meetings.'); pg.fill('#f-risk', 'Meetings move online with no public comment.')
    check(pg.locator('#f-out label:has-text("levee plan reflects") input').is_checked() and pg.locator('#f-out label:has-text("Residents know")').count() == 0, 'the editor shows the arrows, and only later outcomes')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check('Assumes: The board holds open meetings.' in pg.inner_text('#map') and 'Risk: Meetings move online' in pg.inner_text('#map'), 'shows assumptions and risks on the step')
    pg.click('#indBtn'); pg.fill('#f-text', 'Changes to the levee plan that cite residents'); pg.select_option('#f-outcome', 'outcome-plan'); pg.fill('#f-target', '3'); pg.fill('#f-unit', 'changes')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check("No indicator yet for: The levee plan" not in pg.inner_text('#gaps'), 'adds an indicator to an outcome')
    pg.click('[data-add="audiences"]'); pg.fill('#f-text', 'High school teachers'); pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check('No activity reaches: High school teachers' in pg.inner_text('#gaps'), 'flags an audience no activity reaches')
    pg.click('[data-add="activities"]'); pg.fill('#f-text', 'Classroom screenings'); pg.locator('#f-aud label:has-text("High school teachers") input').check(); pg.locator('#f-out label:has-text("levee plan reflects") input').check()
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check('High school teachers' not in pg.inner_text('#gaps') and 'No activity leads to' not in pg.inner_text('#gaps'), 'an activity reaches an audience and leads to an outcome')
    pg.click('[data-edit="outcome-aware"]'); pg.click('#deleteBtn'); pg.wait_for_timeout(200)
    check('People at community screenings' not in pg.inner_text('#indicators'), "deleting an outcome deletes its indicators")
    pg.fill('#goal', 'Residents shape the levee plan.'); pg.locator('#goal').dispatch_event('change')
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    check('Theory of change' in pg.inner_text('#report') and 'Residents shape the levee plan.' in pg.inner_text('#report') and 'Classroom screenings' in pg.inner_text('#report') and 'Risk: Meetings move online with no public comment.' in pg.inner_text('#report'), 'prints the diagram')
    with pg.expect_download() as d:
        pg.click('#csvBtn')
    rows = list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
    check(rows[0][:2] == ['Kind', 'Text'] and any(r[0] == 'Indicator' and r[5].startswith('The levee plan') for r in rows), 'CSV lists every item')
    data = saved_project(pg, fake)
    t = data['theoryOfChange']
    act = next(a for a in t['activities'] if a['text'] == 'Classroom screenings')
    check(t['goal'] == 'Residents shape the levee plan.' and len(t['audiences']) == 3 and act['outcomeIds'] == ['outcome-plan'] and not any(o['id'] == 'outcome-aware' for o in t['outcomes'])
          and 'outcomeIds' not in next(a for a in t['activities'] if a['id'] == 'activity-screenings'), 'saves the theory of change, cleaning up links to a deleted outcome')
    mt = next(o for o in t['outcomes'] if o['id'] == 'outcome-meetings')
    check(mt['outcomeIds'] == ['outcome-plan'] and mt['assumptions'] == 'The board holds open meetings.' and mt['risks'].startswith('Meetings move online') and rows[0][-2:] == ['Assumptions', 'Risks'], 'saves the arrows, assumptions and risks')
    check(data['partners'] == original['partners'], 'other data is unchanged')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_campaign_links(browser, fake):
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'campaign-links', fake)
    open_sample(pg, fake)
    check(pg.locator('#rows .row').count() == 4, 'lists the sample project\'s links')
    check('2 partners, 1 link for them' in pg.inner_text('#from') and '2 indicators, 3 links for them' in pg.inner_text('#from'), 'shows what it reads from the project')
    # One link: existing parameters keep their encoding, old tags go, the #fragment stays last, values are cleaned.
    pg.click('#addBtn')
    pg.select_option('#f-for', 'partner:partner-river-trust')
    check(pg.evaluate("document.getElementById('f-source').value") == 'river-valley-trust' and pg.input_value('#f-label') == 'River Valley Trust', 'picking a partner suggests the source and name')
    pg.fill('#f-base', 'theriverkeeps.example.org/Act?ref=A%20B&utm_source=old&x=1#sign'); pg.locator('#f-base').blur()
    pg.select_option('#f-medium', 'email')
    pg.fill('#f-campaign', 'Levee Comments!'); pg.locator('#f-campaign').blur()
    out = pg.inner_text('#out')
    check(out == 'https://theriverkeeps.example.org/Act?ref=A%20B&x=1&utm_source=river-valley-trust&utm_medium=email&utm_campaign=levee-comments#sign', 'tags the link, keeping parameters and the #fragment (%s)' % out)
    msgs = pg.inner_text('#m-campaign') + pg.inner_text('#m-base')
    check('Changed from "Levee Comments!"' in msgs and "Doesn't follow the naming rule" in msgs and 'https://' in msgs and 'utm_source' in msgs, 'says what it changed and warns about the naming rule')
    pg.click('#m-campaign .msg-act')
    check(re.search(r'utm_campaign=\d{4}-\d{2}_levee-comments#sign$', pg.inner_text('#out')), 'fixes the campaign name to the rule in one click')
    check(pg.locator('#qrBox canvas').count() == 1 and pg.is_enabled('#qrSaveBtn'), 'draws a QR code for the link')
    pg.fill('#f-content', 'kit qr'); pg.locator('#f-content').blur()
    pg.select_option('#f-source', '__custom__'); pg.fill('#f-source-custom', 'newsleter')
    check('newsletter' in pg.inner_text('#m-source'), 'warns about a source close to one already used')
    pg.click('#m-source .msg-act')
    check('utm_source=newsletter' in pg.inner_text('#out'), 'uses the existing source in one click')
    pg.select_option('#f-indicator', 'indicator-comments')
    with pg.expect_download() as d:
        pg.click('#qrSaveBtn')
    png = open(d.value.path(), 'rb').read()
    check(png[:8] == b'\x89PNG\r\n\x1a\n' and d.value.suggested_filename.endswith('.png'), 'downloads the QR code as a PNG')
    pg.click('#copyBtn')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check(pg.locator('#rows .row').count() == 5 and 'For River Valley Trust' in pg.inner_text('#rows'), 'saves the link with who it\'s for')
    pg.fill('#search', 'river valley'); pg.wait_for_timeout(100)
    check(pg.locator('#rows .row').count() == 1, 'searches the links')
    pg.fill('#search', ''); pg.wait_for_timeout(100)
    # A saved combination, then several pages at once.
    pg.click('#bulkBtn')
    pg.select_option('#f-preset', 'preset-screening-kits')
    check(pg.evaluate("document.getElementById('f-medium').value") == 'screening' and pg.input_value('#f-campaign') == '2026-12_levee-comments', 'starts from a saved combination')
    pg.select_option('#f-source', 'newsletter')
    pg.fill('#f-bulk', 'example.org/a\nnot an address\nhttps://example.org/b?x=1#y')
    bulk = pg.inner_text('#bulkOut')
    check('2 ready, 1 to fix' in pg.inner_text('#bulkCount') and 'https://example.org/b?x=1&utm_source=newsletter&utm_medium=screening&utm_campaign=2026-12_levee-comments#y' in bulk, 'tags several pages and points out the bad one')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check(pg.locator('#rows .row').count() == 7, 'saves the links for several pages')
    # The naming rule is kept with the project.
    pg.click('#ruleBtn'); pg.fill('#f-rule', '{yyyy}-{q}_{name}')
    check('-q' in pg.inner_text('#m-rule'), 'shows an example of the rule')
    pg.fill('#f-rule', '{nope}'); check("isn't a word the rule knows" in pg.inner_text('#m-rule'), 'flags a rule it can\'t read')
    pg.fill('#f-rule', '{yyyy}-{q}_{name}'); pg.click('#ruleForm button[type="submit"]'); pg.wait_for_timeout(100)
    check("Campaigns that don't follow the rule" in pg.inner_text('#checks'), 'lists campaigns that don\'t follow a new rule')
    pg.click('#rows [data-qr]'); check(pg.locator('#qrBig canvas').count() == 1, 'shows a large QR code'); pg.click('#qrClose')
    pg.click('#printBtn')
    check(pg.locator('#report img').count() == 7 and 'Hammond Gazette' in pg.inner_text('#report'), 'prints a link sheet with QR codes')
    data = saved_project(pg, fake)
    cl = data['campaignLinks']
    new = [l for l in cl['links'] if l.get('partnerId') == 'partner-river-trust'][0]
    check(cl['convention'] == '{yyyy}-{q}_{name}' and len(cl['links']) == 7 and len(cl['presets']) == 1, 'saves the links, rule and combinations')
    check(new['source'] == 'newsletter' and new['content'] == 'kit-qr' and new['indicatorId'] == 'indicator-comments' and new['base'] == 'https://theriverkeeps.example.org/Act?ref=A%20B&x=1#sign', 'saves each link\'s tags, base address and indicator')
    check(all(data[k] == original[k] for k in ('partners', 'bookings', 'screenings', 'socialPosts', 'theoryOfChange')), 'leaves the records it reads as they were')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_campaign_links_fixes(browser, fake):
    # The naming-rule fix keeps a campaign's own month, and a number that isn't a date.
    ctx, pg, errs = new_page(browser, 'campaign-links', fake)
    open_sample(pg, fake)
    pg.click('#addBtn')
    fixed = []
    for name in ('2025-03-levee-comments', '1000-voices'):
        pg.fill('#f-campaign', name); pg.locator('#f-campaign').blur()
        pg.click('#m-campaign .msg-act')
        fixed.append(pg.input_value('#f-campaign'))
    check(fixed[0] == '2025-03_levee-comments' and re.fullmatch(r'\d{4}-\d{2}_1000-voices', fixed[1]), 'the naming-rule fix keeps the month and number in a name (%s)' % fixed)
    # Importing: a link's own tags win, tags are cleaned, and an address that can't be read is skipped.
    pg.evaluate("document.querySelectorAll('dialog[open]').forEach(d => d.close())")
    import_csv(pg, 'links.csv', 'Short name,Link,Website address,Source,Medium,Campaign,Notes\n'
               'Typo,,riverkeeps org/act,newsletter,email,x,\n'
               'Differs,https://film.org/act?utm_source=instagram&utm_medium=social&utm_campaign=x,,newsletter,,,\n'
               'Messy,https://film.org/b?utm_source=LinkedIn&utm_medium=Social%20Media&utm_campaign=Spring%20Push,,,,,\n'
               'Columns,,film.org/c,Linked In,Email,Big Day,\n'
               'Noted,,,newsletter,email,x,See https://film.org/d?utm_source=old\n')
    rows = pg.inner_text('#oftImpRows')
    check('3 links to add, 2 rows skipped' in pg.inner_text('#oftImpSummary') and 'riverkeeps org/act" isn\'t a web address' in rows and 'No website address' in rows and 'Source "newsletter" doesn\'t match the link' in rows, 'import lists rows it can\'t use and tags that disagree (%s)' % rows)
    pg.click('#oftImpAdd'); pg.wait_for_timeout(200)
    got = {l.get('label'): l for l in saved_project(pg, fake)['campaignLinks']['links']}
    check('Typo' not in got and 'Noted' not in got, 'import skips rows with no address it can read')
    check(got['Differs']['source'] == 'instagram' and 'utm_source=instagram' in got['Differs']['url'], 'an imported link and its tags agree')
    check(got['Messy']['url'] == 'https://film.org/b?utm_source=linkedin&utm_medium=social-media&utm_campaign=spring-push' and [got['Messy'][k] for k in ('source', 'medium', 'campaign')] == ['linkedin', 'social-media', 'spring-push'], 'tags in an imported link are cleaned')
    check(got['Columns']['url'] == 'https://film.org/c?utm_source=linked-in&utm_medium=email&utm_campaign=big-day' and got['Columns']['base'] == 'https://film.org/c', 'tags in imported columns are cleaned')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()
    # Editing a saved link's tags says the address changes, and can keep the old link.
    ctx, pg, errs = new_page(browser, 'campaign-links', fake)
    open_sample(pg, fake)
    n = pg.locator('#rows .row').count()
    pg.locator('#rows [data-edit]').first.click()
    check(pg.locator('#m-out .msg').count() == 0, 'no warning before a saved link is changed')
    pg.fill('#f-content', 'second-poster'); pg.locator('#f-content').blur()
    check('keeps the old one' in pg.inner_text('#m-out'), 'warns that changing a saved link changes its address')
    pg.click('#m-out .msg-act'); pg.wait_for_timeout(200)
    links = saved_project(pg, fake)['campaignLinks']['links']
    old = json.loads(sample)['campaignLinks']['links']
    check(pg.locator('#rows .row').count() == n + 1 and links[:n] == old and links[n]['content'] == 'second-poster' and links[n]['id'] not in [l['id'] for l in old], 'saves it as a new link and keeps the old one')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()
    # Two links for a host made on the same day: the kit prints the one added last.
    d = json.loads(sample)
    d['campaignLinks']['links'] += [{'id': 'link-%s' % n, 'url': 'https://film.org/%s' % n, 'created': '2099-01-01', 'partnerId': 'partner-library'} for n in ('first', 'second')]
    ctx, pg, errs = new_page(browser, 'screening-kit', fake, 'window.__file && (window.__file.text = %s);' % json.dumps(json.dumps(d)))
    if fake:
        open_sample(pg, fake)
    else:
        pg.set_input_files('#fileInput', files=[{'name': 'proj.oft.json', 'mimeType': 'application/json', 'buffer': json.dumps(d).encode()}]); pg.wait_for_timeout(300)
    pg.select_option('#hostSel', 'partner:partner-library'); pg.wait_for_timeout(100)
    pg.click('#printBtn')
    r = pg.inner_text('#report') if pg.is_visible('#report') else pg.evaluate("document.getElementById('report').textContent")
    check('film.org/second' in r and 'film.org/first' not in r, 'of two links from the same day, the kit prints the one added last')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_screening_kit(browser, fake):
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'screening-kit', fake)
    open_sample(pg, fake)
    check('From the project' in pg.inner_text('[data-key="about"]') and 'Written' in pg.inner_text('[data-key="hosting"]') and 'Not done yet' in pg.inner_text('[data-key="discussion"]'), 'marks each section')
    pg.click('[data-edit="promotion"]'); pg.click('#starterBtn')
    check(pg.input_value('#f-text').startswith('Use the poster'), 'starts from our wording')
    pg.check('[data-img="asset-still-levee"]'); pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check('1 image' in pg.inner_text('[data-key="promotion"]'), 'adds approved stills for hosts')
    pg.click('#addBtn'); pg.fill('#ck-t-7', 'Book an accessible room'); pg.select_option('#ck-w-7', '4w'); pg.click('[data-ckdel="5"]')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check('7 items' in pg.inner_text('[data-key="checklist"]'), 'adds and removes checklist items')
    pg.click('[data-edit="contact"]'); pg.fill('#f-text', 'Ana Reyes, ana@example.com'); pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    pg.click('[data-edit="tech"]'); pg.check('#f-hide'); pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    r = pg.inner_text('#report')
    check('Screening kit for hosts' in r and 'When the river that drowned her town' in r and 'Book an accessible room' in r and 'Put out a sign-in sheet' not in r and 'Tech specs' not in r and 'Photo: Teo Ramirez' in r and 'ana@example.com' in r, 'prints the kit')
    pg.select_option('#hostSel', 'partner:partner-library'); pg.wait_for_timeout(100)
    check('The kit for Hammond Public Library' in pg.inner_text('#hostNote') and pg.locator('[data-key="note"]').count() == 1, 'switches to the kit for one host')
    pg.click('[data-edit="note"]'); pg.fill('#f-text', 'Screening on Dec 5 in the community room. Ask for Marcus.'); pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    pg.click('[data-edit="contact"]')
    check(pg.input_value('#f-text') == 'Ana Reyes, ana@example.com', "a host's kit starts from the wording for every host")
    pg.fill('#f-text', 'Marcus Bell at the library, or Ana Reyes'); pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check('For this host' in pg.inner_text('[data-key="contact"]'), 'marks sections changed for the host')
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    r = pg.inner_text('#report')
    check('Screening kit for Hammond Public Library' in r and 'Ask for Marcus.' in r and 'Marcus Bell at the library' in r and 'Book an accessible room' in r, "prints the host's own kit")
    check('Your link for this screening' in r and 'utm_source=hammond-public-library' in r and pg.locator('#report .r-link img').count() == 1, "prints the host's campaign link and its QR code")
    pg.select_option('#hostSel', ''); pg.wait_for_timeout(100)
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    r = pg.inner_text('#report')
    check('Screening kit for hosts' in r and 'Marcus Bell at the library' not in r and 'ana@example.com' in r and 'Your link' not in r, 'the kit for every host is unchanged')
    data = saved_project(pg, fake)
    k = data['screeningKit']
    check(k['hosts'] == {'partner:partner-library': {'note': 'Screening on Dec 5 in the community room. Ask for Marcus.', 'contact': 'Marcus Bell at the library, or Ana Reyes'}}, 'saves what is different for the host')
    check(k['imageIds'] == ['asset-still-levee'] and k['removed'] == ['signin'] and k['checklist'][0]['when'] == '4w' and k['hidden'] == ['tech'] and k['formats'] == ['bluray', 'file'], 'saves the kit')
    check(data['assets'] == original['assets'] and data['partners'] == original['partners'], 'other data is unchanged')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_impact_report(browser, fake):
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'impact-report', fake)
    open_sample(pg, fake)
    st = pg.inner_text('#stats')
    check('4\nscreenings' in st and '85' in st and '0 of 2' in st and pg.input_value('[data-result="indicator-attendance"]') == '140', 'totals screenings, audience, partners and targets')
    pg.fill('#att-screening-library', '120'); pg.locator('#att-screening-library').dispatch_event('change'); pg.wait_for_timeout(100)
    check('205' in pg.inner_text('#stats'), 'records attendance')
    pg.fill('[data-result="indicator-attendance"]', '520'); pg.locator('[data-result="indicator-attendance"]').dispatch_event('change'); pg.wait_for_timeout(100)
    check('1 of 2' in pg.inner_text('#stats'), 'counts targets met')
    pg.fill('#to', '2026-12-31'); pg.locator('#to').dispatch_event('change'); pg.wait_for_timeout(100)
    check('Library premiere' not in pg.inner_text('#screenings'), 'limits screenings to the period')
    pg.click('#addBtn'); pg.fill('#f-quote', 'My students asked to see it again.'); pg.fill('#f-who', 'Teacher'); pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check(pg.locator('#stories .row').count() == 2 and 'Ask before quoting' in pg.inner_text('#stories'), 'adds a story without permission to quote')
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    r = pg.inner_text('#report')
    check('Impact report' in r and 'I never knew the plan was open for comment' in r and 'My students asked' not in r and '520' in r, 'prints results and only the quotes with permission')
    with pg.expect_download() as d:
        pg.click('#csvBtn')
    rows = list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
    check(rows[0][0] == 'Indicator' and len(rows) == 3 and rows[1][5] == '520', 'exports results')
    data = saved_project(pg, fake)
    ir = data['impactReport']
    lib = next(s for s in data['screenings'] if s['id'] == 'screening-library')
    check(ir['periodEnd'] == '2026-12-31' and ir['results']['indicator-attendance']['value'] == 520 and len(ir['stories']) == 2 and lib['attendance'] == 120, 'saves the report and attendance')
    check(data['theoryOfChange'] == original['theoryOfChange'] and data['partners'] == original['partners'], 'other data is unchanged')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_final_cost_report(browser, fake):
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'final-cost-report', fake)
    open_sample(pg, fake)
    t = pg.inner_text('#table')
    check('Above the line' in t and 'The drone day ran over by one setup.' in t and 'Total' in t and pg.input_value('#closeDate') == '2026-10-31', 'shows budget against final cost by account, with notes')
    pg.select_option('#layout', 'line')
    check(pg.locator('#table tbody tr').count() > 30, 'shows every line')
    pg.select_option('#layout', 'top')
    check('Post-production' in pg.inner_text('#table') and pg.locator('#table tbody tr').count() <= 8, 'shows a top sheet')
    pg.select_option('#layout', 'format:budget-format-riverbend')
    check('Personnel' in pg.inner_text('#table') and 'Left out of this format' in pg.inner_text('#table'), "uses a funder's categories")
    pg.click('#table [data-note="category-rb-personnel"]'); pg.fill('#f-note', 'Editing ran a week longer.'); pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check('Editing ran a week longer.' in pg.inner_text('#table'), 'adds a variance note')
    pg.select_option('#status', 'final'); pg.wait_for_timeout(100)
    with pg.expect_download() as d:
        pg.click('#csvBtn')
    rows = list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
    check(rows[0] == ['Section', 'Account or category', 'Line', 'Budget', 'Final cost', 'Variance', 'Note'] and rows[-1][1] == 'Total' and any(r[6] == 'Editing ran a week longer.' for r in rows), 'CSV in the layout picked')
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    r = pg.inner_text('#report')
    check('Final cost report' in r and '(draft)' not in r and 'Riverbend fund budget form' in r and "Accountant's sign-off" not in r, 'prints the final report')
    pg.fill('#saveLabel', 'Draft to the funder'); pg.click('#saveReportBtn'); pg.wait_for_timeout(100)
    pg.fill('#closeDate', '2026-05-12'); pg.locator('#closeDate').dispatch_event('change'); pg.wait_for_timeout(100)
    pg.click('#savedList [data-cmp]'); pg.wait_for_selector('#cmpDialog[open]')
    check('changed between Draft to the funder and Now' in pg.inner_text('#cmpNote') and 'Total' in pg.inner_text('#cmpTable') and '−' in pg.inner_text('#cmpTable'), 'compares a saved final cost report with the report now')
    pg.click('#cmpClose')
    pg.fill('#closeDate', ''); pg.locator('#closeDate').dispatch_event('change'); pg.wait_for_timeout(100)
    check(pg.is_hidden('#soFields'), 'the sign-off page is off to start with')
    pg.check('#so-on'); pg.wait_for_timeout(100)
    pg.fill('#so-name', 'Dana Whitfield'); pg.locator('#so-name').dispatch_event('change'); pg.fill('#so-cred', 'CPA'); pg.locator('#so-cred').dispatch_event('change'); pg.fill('#so-date', '2026-11-20'); pg.locator('#so-date').dispatch_event('change')
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    r = pg.inner_text('#report')
    check(pg.is_visible('#soFields') and "Accountant's sign-off" in r and 'Dana Whitfield, CPA' in r and 'Total final cost' in r and 'Nov 20, 2026' in r and 'books and records' in r, "prints a sign-off page for the accountant")
    data = saved_project(pg, fake)
    f = data['finalCostReport']
    check(f['signOff'] == {'include': True, 'name': 'Dana Whitfield', 'credential': 'CPA', 'date': '2026-11-20'}, 'saves the sign-off, leaving out the usual wording %s' % f.get('signOff'))
    check(f['saved'][0]['label'] == 'Draft to the funder' and f['saved'][0]['rows']['total']['final'] > 0, 'saves the saved report')
    check(f['status'] == 'final' and f['notes']['category-rb-personnel'] == 'Editing ran a week longer.' and f['notes']['account-2100'], 'saves notes and status')
    check(data['budget'] == original['budget'] and data['expenses'] == original['expenses'] and data['costReport'] == original['costReport'], 'the budget and expenses are unchanged')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_grant_reports(browser, fake):
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'grant-reports', fake)
    open_sample(pg, fake)
    check(pg.locator('#rows .row').count() == 1 and 'Drafting' in pg.inner_text('[data-id="grant-county-heritage"]') and '2 deliverables' in pg.inner_text('[data-id="grant-county-heritage"]'), 'lists a report for each awarded grant')
    pg.click('#addBtn')
    before = pg.input_value('#f-narrative')
    pg.select_option('#f-lib', index=1); pg.click('#insertBtn')
    check(pg.input_value('#f-narrative').startswith(before) and len(pg.input_value('#f-narrative')) > len(before) and 'words' in pg.inner_text('#wc'), 'inserts an answer from the narrative library')
    check('Total' in pg.inner_text('#budgetPreview'), 'shows final costs')
    pg.fill('#f-outcomes', 'The footage is now public at the historical society.'); pg.select_option('#f-status', 'submitted'); pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check('Submitted' in pg.inner_text('#rows'), 'marks the report submitted')
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    r = pg.inner_text('#report')
    check('Final report: Riverside County Heritage Trust' in r and 'Budget and final costs' in r and 'The footage is now public' in r and 'Impact' in r and 'I never knew the plan was open' in r, 'prints the report with costs and impact')
    pg.click('#interimBtn')
    check(pg.is_visible('#f-title') and pg.is_visible('#f-grant'), 'adds an interim report, with a name and grant')
    pg.fill('#f-title', 'Six-month report'); pg.fill('#f-pstart', '2026-03-15'); pg.fill('#f-pend', '2026-09-15'); pg.fill('#f-due', '2026-10-01')
    pg.click('#addQBtn'); pg.locator('.q-prompt').nth(0).fill('What did you accomplish?'); pg.locator('.q-limit').nth(0).fill('5')
    pg.locator('.q-answer').nth(0).fill('We digitized every reel in the archive.')
    check('7 of 5 words, 2 over' in pg.inner_text('.q-wc'), "counts each answer against the funder's limit")
    pg.click('#addQBtn'); pg.locator('.q-prompt').nth(1).fill('What changed in the budget?')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check(pg.locator('#rows .row').count() == 2 and 'Six-month report' in pg.inner_text('#rows') and '1 of 2 questions answered' in pg.inner_text('#rows'), 'lists the interim report beside the final one')
    pg.select_option('#printSel', label='Riverside County Heritage Trust, Local history grant: Six-month report'); pg.click('#printBtn'); pg.wait_for_timeout(200)
    r = pg.inner_text('#report')
    check('Six-month report: Riverside County Heritage Trust' in r and 'What did you accomplish?' in r and '7 of 5 words' in r and 'Covers Mar 15, 2026 to Sep 15, 2026' in r and 'Narrative' not in r, "prints an interim report in the funder's own order")
    pg.click('[data-edit="grant-county-heritage"]'); pg.select_option('#f-copyq', index=1)
    check(pg.locator('.q-row').count() == 2 and pg.locator('.q-answer').nth(0).input_value() == '', "copies another report's questions without their answers")
    pg.click('#editorCancel')
    data = saved_project(pg, fake)
    gr = next(x for x in data['grantReports'] if x.get('kind') != 'interim')
    interim = next(x for x in data['grantReports'] if x.get('kind') == 'interim')
    check(interim['title'] == 'Six-month report' and interim['grantId'] == gr['grantId'] and interim['questions'][0]['limit'] == 5 and 'answer' not in interim['questions'][1] and interim['periodEnd'] == '2026-09-15', 'saves the interim report and its questions')
    check(gr['status'] == 'submitted' and gr['submittedDate'] and gr['outcomes'].startswith('The footage') and len(data['grantReports']) == 2, 'saves the report')
    pg.click('[data-edit="%s"]' % interim['id']); pg.click('#deleteBtn'); pg.wait_for_timeout(200)
    check(pg.locator('#rows .row').count() == 1, 'removes an interim report')
    report_uses = [(n['id'], v['id'], u) for n in data['narratives'] for v in n.get('versions', []) for u in v.get('uses', []) if u.get('use') == 'final report']
    strip = lambda ns: [dict(n, versions=[dict(v, uses=[u for u in v.get('uses', []) if u.get('use') != 'final report']) for v in n.get('versions', [])]) for n in ns]
    clean = lambda ns: [dict(n, versions=[{k: x for k, x in v.items() if not (k == 'uses' and not x)} for v in n['versions']]) for n in ns]
    check(data['grants'] == original['grants'] and len(report_uses) == 1 and report_uses[0][2]['grantId'] == gr['grantId'] and clean(strip(data['narratives'])) == clean(original['narratives']), 'the answer used is recorded on its version in the narrative library, and nothing else changes')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_contract_archive(browser, fake):
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'contract-archive', fake)
    open_sample(pg, fake)
    check(pg.locator('#sections .row').count() == 17 and '8 missing a signed copy' in pg.inner_text('#count'), 'indexes every agreement and counts missing copies')
    check('Filed' in pg.inner_text('[data-id="contract-hammond-appearance"]') and 'Original in the office safe' in pg.inner_text('[data-id="contract-hammond-appearance"]') and 'No signed copy linked' in pg.inner_text('[data-id="contract-rchs-license"]'), 'shows filed agreements and missing copies')
    pg.click('[data-f="unsigned"]')
    check(pg.locator('#sections .row').count() == 7, 'filters agreements not signed yet')
    pg.click('[data-f="missing"]')
    pg.click('[data-edit="contract-rchs-license"]')
    check('licenses/' in pg.inner_text('#suggest') and '.pdf' in pg.inner_text('#suggest'), 'suggests a folder and file name')
    pg.fill('#f-path', 'contracts/rchs-license-signed.pdf'); pg.fill('#f-note', 'Countersigned copy'); pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check(pg.locator('#sections .row').count() == 7 and '7 missing' in pg.inner_text('#count'), 'linking a copy files it')
    check('licenses/' in pg.inner_text('#tree') and '(now: contracts/rchs-license-signed.pdf)' in pg.inner_text('#tree'), 'shows the suggested folders')
    pg.click('[data-f="all"]')
    check('Keep until Dec 31, 2033' in pg.inner_text('[data-id="contract-deal-teo"]') and 'Keep for good' in pg.inner_text('[data-id="contract-hammond-appearance"]'), 'shows how long to keep each agreement')
    pg.select_option('[data-keep="crew"]', '3'); pg.wait_for_timeout(100)
    check('Keep until Dec 31, 2029' in pg.inner_text('[data-id="contract-deal-teo"]'), 'changes how long to keep a kind of agreement')
    pg.click('[data-f="past"]')
    check(pg.locator('#sections .row').count() == 0, 'filters agreements past their keep-until date')
    pg.click('[data-f="all"]')
    with pg.expect_download() as d:
        pg.click('#csvBtn')
    rows = list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
    check(rows[0][:3] == ['Tab', 'Folder', 'Agreement'] and len(rows) == 18, 'exports the index')
    ki = rows[0].index('Keep until')
    check(next(r for r in rows if r[2] == next(c['title'] for c in original['contracts'] if c['id'] == 'contract-deal-teo'))[ki] == '2029-12-31', 'the index has the keep-until date')
    with pg.expect_download() as d:
        pg.click('#treeBtn')
    check(open(d.value.path(), encoding='utf-8').read().startswith('the-river-keeps-contracts/'), 'exports the folder layout')
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    check('Contract and release archive' in pg.inner_text('#report') and 'MISSING' in pg.inner_text('#report'), 'prints the index')
    data = saved_project(pg, fake)
    c = next(x for x in data['contracts'] if x['id'] == 'contract-rchs-license')
    a = next(x for x in data['assets'] if x['id'] == c['assetIds'][-1])
    check(a['relativePath'] == 'contracts/rchs-license-signed.pdf' and a['type'] == 'signed contract' and data['contractArchive']['notes']['contract-rchs-license'] == 'Countersigned copy' and data['contractArchive']['retention'] == {'crew': 3}, 'saves the signed copy, note and how long to keep crew agreements')
    check([x for x in data['contracts'] if x['id'] != c['id']] == [x for x in original['contracts'] if x['id'] != c['id']], 'other contracts are unchanged')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def import_script(pg, name, text):
    pg.set_input_files('#scriptInput', files=[{'name': name, 'mimeType': 'text/plain', 'buffer': text.encode('utf-8')}])
    pg.wait_for_timeout(250)

def test_script_breakdown(browser, fake):
    script = (root / 'samples/the-river-keeps-reenactments.fountain').read_text()
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'script-breakdown', fake)
    import_script(pg, 'reenactments.fountain', script)
    check(pg.locator('#rows .row').count() == 5 and 'EXT. RIVERSIDE LEVEE - NIGHT' in pg.inner_text('#rows'), 'a Fountain script imports as scenes')
    cast = pg.inner_text('#castList')
    check(cast.index('1. EDITH') < cast.index('2. MR. PRYOR') < cast.index('3. WALT') and '4. JOSIE' in cast, 'characters are found and numbered by how many scenes they speak in')
    check('5 scenes, 1 7/8 pages' in pg.inner_text('#count'), 'counts scenes and pages in eighths (%s)' % pg.inner_text('#count'))
    import_script(pg, 'notes.txt', 'Just some notes, no scenes here.\n')
    check('Couldn\'t find any scenes' in pg.inner_text('#toast'), 'a file with no scene headings says so')
    ctx.close()
    ctx, pg, errs = new_page(browser, 'script-breakdown', fake)
    open_sample(pg, fake)
    check(pg.locator('#rows .row').count() == 5 and 'Riverside levee' in pg.inner_text('[data-id="scene-1"]') and 'Props: 4' in pg.inner_text('[data-id="scene-1"]'), 'the sample shows its scenes with locations and elements')
    pg.click('[data-edit="scene-2"]')
    pg.click('#addElBtn'); row = pg.locator('#elRows .el-row').last
    row.locator('.e-cat').select_option('animals'); row.locator('.e-name').fill('Barn cat')
    pg.fill('#newCast', 'Doctor Lind'); pg.click('#newCastBtn')
    check(pg.is_checked('#castChecks input:last-of-type') and 'DOCTOR LIND' in pg.inner_text('#castChecks'), 'a new character can be added from a scene')
    pg.fill('#f-eighths', 'one page'); pg.click('#editorSubmit')
    check(pg.is_visible('#editor'), 'a length that isn\'t in eighths is refused')
    pg.fill('#f-eighths', '1 2/8'); pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    t = pg.inner_text('[data-id="scene-2"]')
    check('1 2/8 pg' in t and 'Animals: 1' in t and '5. DOCTOR LIND' in t, 'saves the length, elements and cast of a scene')
    pg.click('[data-cast="character-edith"]')
    pg.select_option('#c-person', '__new'); pg.fill('#c-new', 'Clara Voss'); pg.click('#castForm button[type=submit]'); pg.wait_for_timeout(200)
    check('Played by Clara Voss' in pg.inner_text('#castList'), 'casting a character adds the actor')
    pg.select_option('[data-set="1"]', '__new'); pg.wait_for_timeout(200)
    check('Hammond House - Attic' in pg.inner_text('[data-id="scene-4"]'), 'a set can get a new location named after it')
    rows = csv_rows(pg)
    check(rows[0][:8] == ['Scene', 'Heading', 'Int/Ext', 'Set', 'Time', 'Pages', 'Script page', 'Cast'] and any(r[0] == '1' and 'Sandbags' in r[9] and r[-3] == 'Riverside levee' for r in rows), 'CSV has a row per scene with its elements by kind')
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    rep = pg.inner_text('#report')
    check(pg.locator('#report .r-sheet').count() == 5 and 'Clara Voss' in rep and 'Rain towers' in rep, 'prints a breakdown sheet for each scene')
    # A newer draft: scene 5 cut, a scene 6 added. Tags on the scenes that stay are kept.
    newer = script.replace('EXT. RIVERSIDE LEVEE - DAY #5#', 'EXT. MAIN STREET - DAY #6#')
    import_script(pg, 'reenactments-v2.fountain', newer)
    check(pg.locator('#rows .row.is-gone').count() == 1 and 'Not in the current script' in pg.inner_text('[data-id="scene-5"]') and 'MAIN STREET' in pg.inner_text('#rows'), 'a newer draft adds new scenes and flags the ones that were cut')
    check('Props: 4' in pg.inner_text('[data-id="scene-1"]') and 'Animals: 1' in pg.inner_text('[data-id="scene-2"]'), 'what you tagged stays on the scenes that are still there')
    pg.click('[data-edit="scene-5"]'); pg.click('#deleteBtn'); pg.wait_for_timeout(200)
    data = saved_project(pg, fake)
    s2 = next(s for s in data['scenes'] if s['id'] == 'scene-2')
    edith = next(c for c in data['characters'] if c['id'] == 'character-edith')
    clara = next(p for p in data['people'] if p['name'] == 'Clara Voss')
    check(s2['eighths'] == 3 and any(e['category'] == 'animals' and e['name'] == 'Barn cat' for e in s2['elements']) and edith['personId'] == clara['id'] and clara['role'] == 'Cast', 'scenes, cast and the actor are saved, with lengths from the newer draft')
    check(len(data['scenes']) == 5 and not any(s['id'] == 'scene-5' for s in data['scenes']) and 'MAIN STREET' in data['script']['text'] and data['script']['fileName'] == 'reenactments-v2.fountain', 'the removed scene is gone and the newer script is kept')
    check(data['shootDays'] == original['shootDays'] and data['callSheets'] == original['callSheets'], 'other data is unchanged')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_stripboard(browser, fake):
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'stripboard', fake, viewport={'width': 1280, 'height': 1600})
    open_sample(pg, fake)
    pool = lambda: [x.get_attribute('data-scene') for x in pg.locator('.day.is-pool [data-scene]').all()]
    day = lambda d: [x.get_attribute('data-scene') for x in pg.locator('.day[data-day="%s"] [data-scene]' % d).all()]
    check(pool() == ['scene-1', 'scene-5'] and day('shootday-nov-1') == ['scene-2', 'scene-4'], 'scenes not yet scheduled wait above the shoot days')
    check('Day 5' not in pg.inner_text('#board') and 'Day 3 · ' in pg.inner_text('.day[data-day="shootday-nov-1"]') and '5/8 pages' in pg.inner_text('.day[data-day="shootday-nov-1"]'), 'days are numbered among the shoot days, with page counts')
    pg.select_option('[data-scene="scene-1"] [data-move]', 'shootday-nov-1'); pg.wait_for_timeout(150)
    check(day('shootday-nov-1') == ['scene-2', 'scene-4', 'scene-1'] and 'Company move' in pg.inner_text('.day[data-day="shootday-nov-1"]'), 'a strip moves to a day from its menu, and two places in a day is a company move')
    pg.click('[data-scene="scene-1"] [data-up]'); pg.wait_for_timeout(150)
    check(day('shootday-nov-1') == ['scene-2', 'scene-1', 'scene-4'], 'the arrows reorder strips within a day')
    pg.click('#addBtn'); pg.fill('#f-date', '2027-03-17'); pg.click('#editorSubmit'); pg.wait_for_timeout(150)
    new_day = pg.locator('.day').last.get_attribute('data-day')
    check(pg.locator('.day:not(.is-pool)').count() == 5 and 'Wed, Mar 17, 2027' in pg.inner_text('.day[data-day="%s"]' % new_day), 'adds a shoot day')
    pg.drag_and_drop('[data-scene="scene-5"]', '.day[data-day="%s"] .strips' % new_day); pg.wait_for_timeout(150)
    check(day(new_day) == ['scene-5'] and pool() == [], 'a strip can be dragged to a day')
    rows = csv_rows(pg)
    check(rows[0][:3] == ['Day', 'Date', 'Scene'] and ['Day 3', '2026-11-10', '1'] == rows[2][:3] and any(r[0] == 'Day 5' and r[2] == '5' for r in rows), 'CSV lists scenes by day in shooting order')
    pg.click('#printBtn'); pg.wait_for_timeout(150)
    check('Company move' in pg.inner_text('#report') and 'Day 5' in pg.inner_text('#report'), 'prints the board day by day')
    data = saved_project(pg, fake)
    days = {d['id']: d for d in data['shootDays']}
    check(days['shootday-nov-1']['sceneIds'] == ['scene-2', 'scene-1', 'scene-4'] and days['shootday-nov-1']['title'] == 'Ruth reads from the diary', 'the schedule is saved on the shoot days, keeping their titles')
    check(days[new_day]['date'] == '2027-03-17' and days[new_day]['kind'] == 'shoot' and days[new_day]['title'] == 'Scene 5' and days[new_day]['locationId'] == 'location-riverside-levee', 'a new day goes to the shooting calendar with its scenes and place')
    check(data['scenes'] == original['scenes'] and data['callSheets'] == original['callSheets'], 'other data is unchanged')
    pg.click('[data-editday="%s"]' % new_day); pg.click('#deleteBtn'); pg.wait_for_timeout(150)
    check(pool() == ['scene-5'], 'removing a day puts its scenes back')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_day_out_of_days(browser, fake):
    d = json.loads(sample)
    for s in d['shootDays']:
        if s['id'] == 'shootday-may-2': s['sceneIds'] = ['scene-5']
        if s['id'] == 'shootday-may-travel-out': s['personIds'].append('person-marcus-bell')
    for c in d['characters']:
        if c['id'] == 'character-walt': c['personId'] = 'person-marcus-bell'
    text = json.dumps(d)
    ctx, pg, errs = new_page(browser, 'day-out-of-days', fake)
    open_text(pg, fake, text)
    codes = lambda cid: [x.strip() for x in pg.locator('tr[data-id="%s"] td.c' % cid).all_inner_texts()]
    check(pg.locator('#table thead th').count() == 8, 'a column for each shoot day with scenes and each travel day with an actor')
    check(codes('character-walt') == ['T', 'SWD', '', 'PWF'], 'Walt travels, then works with a long gap, so he is dropped and picked up (%s)' % codes('character-walt'))
    check(codes('character-edith') == ['', 'SWD', 'PWF', ''], 'Edith starts, is dropped and picked up for her last day (%s)' % codes('character-edith'))
    pg.click('#settingsBtn'); pg.fill('#s-drop', '0'); pg.click('#settingsForm button[type=submit]'); pg.wait_for_timeout(150)
    check(codes('character-walt') == ['T', 'SW', 'H', 'WF'] and codes('character-josie') == ['', 'SW', 'WF', ''], 'with no drops, the days between are holds')
    w = pg.inner_text('tr[data-id="character-walt"]')
    check('Marcus Bell' in w and w.split()[-3:] == ['2', '1', '1'], 'counts work, hold and travel days (%s)' % w.split()[-3:])
    rows = csv_rows(pg)
    check(rows[0][:3] == ['Cast', 'Character', 'Played by'] and rows[0][-5:] == ['Work', 'Hold', 'Travel', 'Start', 'Finish'] and any(r[1] == 'WALT' and r[-2] == '2026-05-11' for r in rows), 'CSV has the codes and counts')
    pg.click('#printBtn'); pg.wait_for_timeout(150)
    check('SW start work' in pg.inner_text('#report') and 'WALT' in pg.inner_text('#report'), 'prints the grid with what the codes mean')
    data = saved_project(pg, fake)
    check(data['dayOutOfDays'] == {'dropDays': 0} and data['shootDays'] == d['shootDays'], 'the drop setting is saved and nothing else changes')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_sides(browser, fake):
    ctx, pg, errs = new_page(browser, 'sides', fake)
    pg.clock.set_fixed_time('2026-11-01T09:00:00')  # the sides open on the next shoot day, so pin today before the sample's November days
    open_sample(pg, fake)
    check(pg.input_value('#daySel') == 'shootday-nov-1' and pg.locator('#pages .sp').count() == 2, 'opens on the next day with scenes, one side per script page')
    pages = pg.inner_text('#pages')
    check(all(x in pages for x in ['START 2', 'END 2', 'START 4', 'END 4']) and 'START 1' not in pages, 'marks where each of the day\'s scenes starts and ends')
    check(pg.locator('#pages .out').count() > 5 and pg.locator('#pages .e-scene:not(.out)').count() == 2, 'crosses out the scenes that aren\'t on the day')
    pg.select_option('#daySel', 'shootday-mar-1'); pg.wait_for_timeout(100)
    check('START 3' in pg.inner_text('#pages') and '1 scene' in pg.inner_text('#count'), 'another day shows its own scenes')
    pg.select_option('#daySel', 'shootday-nov-1')
    pg.check('input[name="size"][value="half"]'); pg.click('#printBtn'); pg.wait_for_timeout(150)
    check(pg.get_attribute('#report', 'class') == 'report half' and pg.locator('#report .r-sheet').count() == 1 and pg.locator('#report .r-sheet .sp').count() == 2, 'half size puts two pages on a sheet')
    pg.check('input[name="size"][value="full"]'); pg.click('#printBtn'); pg.wait_for_timeout(150)
    check(pg.locator('#report .r-sheet').count() == 2, 'full size prints a sheet per page')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()
    d = json.loads(sample)
    d['script']['text'] = d['script']['text'].replace('INT. HAMMOND HOUSE - ATTIC - DAY #4#', 'INT. BARN - DAY #9#')
    ctx, pg, errs = new_page(browser, 'sides', fake)
    pg.clock.set_fixed_time('2026-11-01T09:00:00')
    open_text(pg, fake, json.dumps(d))
    check('Not in the script text' in pg.inner_text('#onList') and pg.locator('#pages .sp').count() == 1, 'a scheduled scene that isn\'t in the script text is pointed out')
    ctx.close()
    # The call sheet for a day with scenes opens its sides, with the project.
    ctx, pg, errs = new_page(browser, 'call-sheet', fake)
    open_sample(pg, fake)
    pg.click('#addBtn'); pg.fill('#f-date', '2026-05-13'); pg.dispatch_event('#f-date', 'change')
    check(not pg.is_visible('#sidesBtn'), 'a call sheet for a day with no scenes has no sides')
    pg.fill('#f-date', '2026-11-10')
    check(pg.is_visible('#sidesBtn'), 'a call sheet for a day with scenes offers its sides')
    with ctx.expect_page() as pop:
        pg.click('#sidesBtn')
    sp = pop.value
    sp.wait_for_function("document.getElementById('filmMeta').textContent.trim() !== ''")
    sp.wait_for_timeout(200)
    check('#day=shootday-nov-1' in sp.url and sp.locator('#pages .sp').count() == 2, 'the sides open in a new tab with the project and the day')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

PNG_1PX = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAgAAAAFCAIAAAD38zoCAAAAEklEQVR4nGNgYGD4z4AJMIUAAJ4AAf7c5yAAAAAASUVORK5CYII=')

def test_shot_list(browser, fake):
    original = json.loads(sample)
    ctx, pg, errs = new_page(browser, 'shot-list', fake)
    open_sample(pg, fake)
    heads = pg.locator('.group-head').all_inner_texts()
    check(len(heads) == 3 and heads[0].startswith('Scene 1: EXT. RIVERSIDE LEVEE') and heads[2].startswith('River b-roll'), 'shots are grouped by scene in script order, then by group')
    check('Sources: Sandbag line on Front Street, 1993' in pg.inner_text('#list .row[data-id="shot-1a"]'), 'a shot shows the research log sources it links to')
    pg.click('#addBtn'); pg.select_option('#f-scene', 'scene-2')
    check(pg.input_value('#f-number') == '2C' and pg.is_hidden('#groupField'), 'a new shot in a scene is numbered after the others')
    pg.fill('#f-desc', 'Josie wakes under the coat'); pg.select_option('#f-size', 'Close-up'); pg.select_option('#f-move', 'Push in'); pg.fill('#f-lens', '85mm')
    pg.set_input_files('#frameInput', files=[{'name': 'frame.png', 'mimeType': 'image/png', 'buffer': PNG_1PX}]); pg.wait_for_timeout(300)
    check(pg.locator('#framePreview img').count() == 1, 'a picture becomes the shot\'s frame')
    check(pg.locator('#oftLinks input[type=checkbox]').count() == len(original['sources']), 'the shot editor lists every source in the research log')
    pg.check('#oftLinks input[value="source-courier-series"]')
    pg.click('#editorSubmit'); pg.wait_for_timeout(150)
    pg.click('#addBtn'); pg.select_option('#f-scene', ''); pg.fill('#f-group', 'River b-roll'); pg.dispatch_event('#f-scene', 'change')
    check(pg.input_value('#f-number') == '2', 'a shot with no scene is numbered within its group')
    pg.fill('#f-desc', 'Sandbags at the gate'); pg.click('#editorSubmit'); pg.wait_for_timeout(150)
    pg.check('[data-done="shot-1b"]'); pg.wait_for_timeout(100)
    check('2 of 8 shots done' in pg.inner_text('#progText'), 'ticking a shot done counts it')
    pg.check('#hideDone'); pg.wait_for_timeout(100)
    check(pg.locator('#list .row').count() == 6, 'hides shots already done')
    pg.uncheck('#hideDone'); pg.click('#boardViewBtn'); pg.wait_for_timeout(100)
    check(pg.locator('#board .frame').count() == 8 and pg.locator('#board img.pic').count() == 1, 'the storyboard shows a frame for every shot')
    rows = csv_rows(pg)
    check(rows[0] == ['Scene', 'Shot', 'Size', 'Angle', 'Movement', 'Lens', 'What we see', 'Notes', 'Done'] and ['2', '2C', 'Close-up', '', 'Push in', '85mm', 'Josie wakes under the coat', '', ''] in rows and any(r[0] == 'River b-roll' and r[1] == '2' for r in rows), 'CSV lists every shot with its scene')
    pg.click('#printBoardBtn'); pg.wait_for_timeout(150)
    check(pg.locator('#report .r-frame').count() == 8 and 'Storyboard' in pg.inner_text('#report'), 'prints as a storyboard')
    pg.click('#printBtn'); pg.wait_for_timeout(150)
    check(pg.locator('#report table').count() == 3 and 'Shot list' in pg.inner_text('#report'), 'prints as a shot list')
    data = saved_project(pg, fake)
    new = next(s for s in data['shots'] if s.get('number') == '2C')
    check(new['sceneId'] == 'scene-2' and new['frame'].startswith('data:image/jpeg;base64,') and new['movement'] == 'Push in' and next(s for s in data['shots'] if s['id'] == 'shot-1b')['done'] is True, 'shots and frames are saved')
    check(new.get('sourceIds') == ['source-courier-series'], 'a shot saves the sources it links to')
    check(data['scenes'] == original['scenes'] and data['shootDays'] == original['shootDays'], 'other data is unchanged')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def scene_take_sample():
    d = json.loads(sample)
    sheet = dict(d['callSheets'][0], id='callsheet-nov-10', date='2026-11-10', dayLabel='Day 3', weather='Rain, 45°F', locationId='location-hammond-house')
    d['callSheets'].append(sheet)
    d['mediaReports'].append({'id': 'report-a009', 'kind': 'camera', 'shootDayId': 'shootday-nov-1', 'date': '2026-11-10', 'roll': 'A009', 'clips': [
        {'id': 'clip-a009-1', 'clip': 'A009C001', 'scene': '2', 'shot': '2A', 'take': '1'},
        {'id': 'clip-a009-2', 'clip': 'A009C002', 'scene': '2', 'shot': '2A', 'take': '2', 'good': True, 'scriptNotes': 'Lamp flickers on the line'},
        {'id': 'clip-a009-3', 'clip': 'A009C003', 'scene': '2', 'shot': '2B', 'take': '1'}]})
    return json.dumps(d)

def test_scene_takes(browser, fake):
    text = scene_take_sample()
    ctx, pg, errs = new_page(browser, 'call-sheet', fake)
    open_text(pg, fake, text)
    pg.click('tr[data-id="callsheet-nov-10"]'); pg.wait_for_timeout(150)
    check(pg.is_visible('#scenesBox') and 'Shots 2A, 2B' in pg.inner_text('#sceneList') and '4. INT. HAMMOND HOUSE - ATTIC' in pg.inner_text('#sceneList'), 'the call sheet lists the day\'s scenes and shots')
    pg.click('#printBtn'); pg.wait_for_timeout(150)
    check('Scenes' in pg.inner_text('#report') and '2A, 2B' in pg.inner_text('#report'), 'the printed call sheet has the scenes')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()
    ctx, pg, errs = new_page(browser, 'camera-sound-reports', fake)
    open_text(pg, fake, text)
    check('Scene 2' in pg.inner_text('[data-id="report-a009"]'), 'a camera report shows the scenes it covers')
    rows = csv_rows(pg)
    check(rows[0][15:19] == ['Scene', 'Shot or setup', 'Take', "Script supervisor's notes"] and any(r[8] == 'A009C002' and r[15:19] == ['2', '2A', '2', 'Lamp flickers on the line'] for r in rows), 'CSV has scene, setup, take and the script supervisor\'s notes')
    pg.click('#printBtn'); pg.wait_for_timeout(150)
    check('2A-2' in pg.inner_text('#report') and 'Script: Lamp flickers' in pg.inner_text('#report'), 'the printed report has slate numbers and notes')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()
    ctx, pg, errs = new_page(browser, 'daily-production-report', fake)
    open_text(pg, fake, text)
    pg.click('#addBtn'); pg.select_option('#f-day', 'shootday-nov-1'); pg.wait_for_timeout(150)
    check(pg.input_value('#f-weather') == 'Rain, 45°F', 'the weather comes from the call sheet')
    check(pg.locator('#sceneChecks input').count() == 2 and '2 setups, 3 takes, 1 circled' in pg.inner_text('#slateCounts'), 'the day\'s scenes are listed, with setups and takes from the camera reports')
    pg.check('#sceneChecks input[value="scene-2"]'); pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    pg.click('#printBtn'); pg.wait_for_timeout(150)
    rep = pg.inner_text('#report')
    check('1 of 2' in rep and '3/8' in rep and "Script supervisor's report" in rep and 'Lamp flickers on the line' in rep and 'Rain, 45°F' in rep, 'the printed report counts scenes, pages, setups and takes, with the script supervisor\'s page and the weather')
    data = saved_project(pg, fake)
    r = next(x for x in data['dailyReports'] if x['shootDayId'] == 'shootday-nov-1')
    check(r['completedSceneIds'] == ['scene-2'] and r['weather'] == 'Rain, 45°F', 'finished scenes and the weather are saved')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_budget_links(browser, fake):
    ctx, pg, errs = new_page(browser, 'gear-list', fake)
    open_sample(pg, fake)
    pg.click('#oftCostsBtn')
    rows = pg.inner_text('#oftCostsList')
    check('Prime lens set' in rows and 'Wireless' in rows, 'the gear list offers its rentals for the budget')
    check(pg.locator('#oftCostsList tbody tr').count() == 4 and pg.input_value('#oftCostsAccount') == 'account-2100', 'three rentals packed for shoot days, and the equipment account is suggested')
    pg.click('#oftCostsSend'); pg.wait_for_timeout(200)
    pg.click('[data-edit="gear-led"]'); pg.fill('#f-day', '120'); pg.click('#editorForm button[type=submit]'); pg.wait_for_timeout(200)
    data = saved_project(pg, fake)
    lines = [l for l in data['budget']['lines'] if (l.get('source') or {}).get('tool') == 'gear-list']
    led = next(l for l in lines if l['source']['id'] == 'gear-led')
    wl = next(l for l in lines if l['source']['id'] == 'gear-wireless')
    check(len(lines) == 3 and all(l['accountId'] == 'account-2100' for l in lines) and led['rate'] == 120 and wl['quantity'] == 2 and wl['unit'] == 'Days' and data['budgetLinks']['gear-list']['accountId'] == 'account-2100', 'each rental gets a budget line that follows the gear list')
    ctx.close()
    text = json.dumps(data)
    ctx, pg, errs2 = new_page(browser, 'travel-sheet', fake)
    open_text(pg, fake, text)
    pg.click('[data-edit="trip-spring-flood"]'); pg.fill('#f-perdiem', '60'); pg.click('#editorForm button[type=submit]'); pg.wait_for_timeout(150)
    pg.click('#oftCostsBtn')
    check('Spring flood trip: per diems' in pg.inner_text('#oftCostsList') and '$720.00' in pg.inner_text('#oftCostsList') and pg.input_value('#oftCostsAccount') == 'account-2200', 'per diems are a day for each person on the trip')
    pg.click('#oftCostsSend'); pg.wait_for_timeout(150)
    data = saved_project(pg, fake)
    pd = next(l for l in data['budget']['lines'] if (l.get('source') or {}).get('id') == 'trip-spring-flood-perdiem')
    check(pd['quantity'] == 4 and pd['multiplier'] == 3 and pd['rate'] == 60, 'the per diem line is days × people × rate')
    ctx.close()
    ctx, pg, errs3 = new_page(browser, 'budget', fake)
    open_text(pg, fake, json.dumps(data))
    check('From the gear list' in pg.inner_text('[data-line="%s"]' % led['id']) and 'From the deal memo for Teo Ramirez' in pg.inner_text('[data-line="line-2000-5"]'), 'the budget says where each kept-up line comes from')
    ctx.close()
    ctx, pg, errs4 = new_page(browser, 'coi-permit-tracker', fake)
    open_text(pg, fake, json.dumps(data))
    pg.click('[data-edit="contract-permit-levee"]'); pg.fill('#f-fee', '250'); pg.click('#editorForm button[type=submit]'); pg.wait_for_timeout(150)
    pg.click('#oftCostsBtn')
    check('Riverside film office' in pg.inner_text('#oftCostsList') and pg.input_value('#oftCostsAccount') == 'account-2300', 'a permit fee goes to the locations account')
    pg.click('#oftCostsSend'); pg.wait_for_timeout(150)
    pg.click('#oftCostsBtn'); pg.click('#oftCostsStop'); pg.wait_for_timeout(150)
    data = saved_project(pg, fake)
    check(any(l['description'].startswith('Permit: Riverside film office') and 'source' not in l for l in data['budget']['lines']) and 'coi-permit-tracker' not in data.get('budgetLinks', {}), 'stopping keeps the lines but no longer updates them')
    check(not errs and not errs2 and not errs3, 'no page errors %s %s %s' % (errs, errs2, errs3))
    ctx.close()

def test_spent_and_committed(browser, fake):
    ctx, pg, errs = new_page(browser, 'cash-flow', fake, fixed_today('2026-11-01'))
    open_sample(pg, fake)
    flow = pg.inner_text('#flow')
    check('Spent' in flow and pg.locator('#flow td.spent').filter(has_text='$').count() >= 1, 'cash flow shows what was spent each month')
    check('2200 Travel and lodging' in pg.inner_text('#spentList'), 'and each account\'s spending against the plan')
    rows = csv_rows(pg)
    check(rows[0][-2:] == ['Spent', 'Spent over the plan'], 'the CSV has the spending')
    ctx.close()
    ctx, pg, errs2 = new_page(browser, 'budget-to-actuals', fake)
    open_sample(pg, fake)
    t = pg.inner_text('#table')
    check('Committed' in t and 'Remaining' in t, 'the cost report has committed and remaining columns')
    pg.click('#addPoBtn'); pg.fill('#po-number', 'PO-001'); pg.fill('#po-vendor', 'Valley Lab'); pg.fill('#po-amount', '1500'); pg.select_option('#po-line', index=1)
    line = pg.eval_on_selector('#po-line', 'e => e.value')
    pg.click('#poForm button[type=submit]'); pg.wait_for_timeout(150)
    check('PO-001, Valley Lab' in pg.inner_text('#poList'), 'adds a purchase order')
    rows = csv_rows(pg)
    head = rows[0]
    po_row = next(r for r in rows[1:] if r[2] and r[head.index('Committed')] not in ('', '0.00'))
    check(head[-2:] == ['Committed', 'Remaining'] and float(po_row[head.index('Committed')]) > 0, 'committed amounts are in the CSV')
    data = saved_project(pg, fake)
    check(data['costReport']['purchaseOrders'][0]['lineId'] == line and data['costReport']['purchaseOrders'][0]['amount'] == 1500, 'the purchase order is saved')
    check(not errs and not errs2, 'no page errors %s %s' % (errs, errs2))
    ctx.close()

def test_shared_links(browser, fake):
    # Release status in the clearance log and call sheet
    ctx, pg, errs = new_page(browser, 'clearance-log', fake)
    open_sample(pg, fake)
    pg.click('tr[data-id="sample-01"] .el-name'); pg.click('#whoWhere summary')
    pg.check('#f-people input[value="person-ruth-hammond"]'); pg.check('#f-people input[value="person-leon-pryor"]')
    pg.click('#editorSubmit'); pg.wait_for_timeout(150)
    row = pg.inner_text('tr[data-id="sample-01"]')
    check('Ruth Hammond: release signed' in row and 'Leon Pryor: release not signed yet' in row, 'the clearance log shows the release status of the people in an element')
    pg.click('tr[data-id="sample-01"] .el-name')
    pg.set_input_files('#licInput', files=[{'name': 'march-footage-license.pdf', 'mimeType': 'application/pdf', 'buffer': b'%PDF-1.4 fake'}])
    check(pg.input_value('#f-licFile') == 'licenses/march-footage-license.pdf', 'picking a license file fills in where it is')
    pg.click('#editorSubmit'); pg.wait_for_timeout(150)
    pg.click('tr[data-id="sample-01"] .el-name')
    check(pg.input_value('#f-licFile') == 'licenses/march-footage-license.pdf', 'the license file stays with the element')
    pg.click('#editorCancel')
    data = saved_project(pg, fake)
    el1 = next(e for e in data['thirdPartyElements'] if e['id'] == 'sample-01')
    lic = next(a for a in data['assets'] if a['id'] == el1['licenseAssetId'])
    check(lic['type'] == 'license file' and lic['relativePath'] == 'licenses/march-footage-license.pdf', 'the license file is saved as an asset linked from the element')
    check(el1['personIds'] == ['person-ruth-hammond', 'person-leon-pryor'], 'the people in an element are saved')
    ctx.close()
    ctx, pg, errs2 = new_page(browser, 'call-sheet', fake)
    open_sample(pg, fake)
    pg.click('tr[data-id="callsheet-day-1"]'); pg.wait_for_timeout(150)
    check('Release signed' in pg.inner_text('[data-person="person-ruth-hammond"]') and pg.is_visible('#permitBox') and 'Riverside film office' in pg.inner_text('#permitList'), 'the call sheet shows releases and the day\'s permits')
    ctx.close()
    # Favorite moments into the paper edit, and moments linked to clips
    d = json.loads(sample)
    for i in d['interviews']:
        if i['id'] == 'interview-daniel': i['moments'][1]['clipId'] = 'clip-a001-2'
    ctx, pg, errs3 = new_page(browser, 'paper-edit', fake)
    open_text(pg, fake, json.dumps(d))
    pg.click('#favBtn')
    check(pg.locator('#favList input').count() == 2, 'the paper edit offers the interview log\'s favorite moments')
    pg.select_option('#favScene', '__new'); pg.click('#favAdd'); pg.wait_for_timeout(150)
    data = saved_project(pg, fake)
    sc = next(s for s in data['paperEdit']['scenes'] if s['title'] == 'Favorite moments')
    check(len(sc['bites']) == 2 and all(b.get('momentId') for b in sc['bites']) and any(b.get('clipName') == 'A001C002' for b in sc['bites']), 'they become bites, with the clip a moment is linked to')
    pg.click('#favBtn')
    check(pg.locator('#favList input').count() == 0, 'moments already brought in aren\'t offered again')
    ctx.close()
    # QC issues and cuts
    ctx, pg, errs4 = new_page(browser, 'qc-tracker', fake)
    open_sample(pg, fake)
    pg.click('[data-edit="qc-2"]'); pg.select_option('#f-cut', 'cut-locked-12'); pg.click('#editorSubmit'); pg.wait_for_timeout(150)
    check('Found in Locked cut v12' in pg.inner_text('[data-id="qc-2"]'), 'a QC issue names the cut it was found in')
    text = json.dumps(saved_project(pg, fake))
    ctx.close()
    ctx, pg, errs5 = new_page(browser, 'cut-tracker', fake)
    open_text(pg, fake, text)
    check('open QC issue' in pg.inner_text('[data-id="cut-locked-12"]'), 'the cut tracker shows the open QC issues found in a cut')
    pg.click('[data-edit="cut-locked-12"]'); pg.fill('#f-file', 'exports/locked-v12.mov'); pg.click('#editorSubmit'); pg.wait_for_timeout(150)
    check('File: exports/locked-v12.mov' in pg.inner_text('[data-id="cut-locked-12"]'), 'a cut links to its exported file')
    ctx.close()
    # The finance plan and the funder CRM
    ctx, pg, errs6 = new_page(browser, 'finance-plan', fake)
    open_sample(pg, fake)
    pg.click('[data-edit="source-public-tv"]'); pg.select_option('#f-funder', 'funder-public-tv'); pg.click('#editorForm button[type=submit]'); pg.wait_for_timeout(150)
    check('Regional public television' in pg.inner_text('[data-id="source-public-tv"]'), 'a finance plan source names its organization')
    text = json.dumps(saved_project(pg, fake))
    ctx.close()
    ctx, pg, errs7 = new_page(browser, 'funder-crm', fake)
    open_text(pg, fake, text)
    check('Finance plan: presale, pending, $40,000' in pg.inner_text('[data-id="funder-public-tv"]') and 'Finance plan: grant, prospective' in pg.inner_text('[data-id="funder-riverbend"]'), 'the funder CRM shows the money in the finance plan from each organization')
    ctx.close()
    # The smaller links, each through the shared picker
    links = [('risk-plan', 'risk-spring-flood', 'tripId', 'trip-spring-flood', 'Trip: Spring flood trip'), ('bookings', 'booking-riverside-library', 'screeningId', 'screening-library', 'Screening: Library premiere'),
             ('field-journal', 'journal-levee-dawn', 'interviewId', 'interview-daniel', 'Interview: Daniel Okafor'), ('research-log', 'source-rchs-aerial', 'cardId', 'card-roof', 'In the cut: ')]
    errs8 = []
    for tool, rec, key, val, label in links:
        ctx, pg, e = new_page(browser, tool, fake)
        open_sample(pg, fake)
        pg.click('[data-edit="%s"]' % rec); pg.select_option('#oftLink-%s' % key, val)
        pg.locator('dialog[open] button[type=submit]').first.click(); pg.wait_for_timeout(150)
        saved = saved_project(pg, fake)
        flat = json.dumps(saved)
        check(label in pg.inner_text('#main') and ('"%s": "%s"' % (key, val)) in flat, '%s links to another tool: %s' % (tool, label))
        errs8 += e
        ctx.close()
    for tool, rec, key, val, label in [('structure-board', 'card-roof', 'assetIds', 'clip-a001c001', 'Clips:'), ('subject-tracker', 'subject-ruth', 'locationIds', 'location-hammond-house', 'Locations: Hammond house'), ('security-checklist', 'check-diary-scans', 'gearIds', 'gear-camera-body', 'Devices: Cinema camera body')]:
        ctx, pg, e = new_page(browser, tool, fake)
        open_sample(pg, fake)
        pg.click('[data-edit="%s"]' % rec); pg.check('input[name="oftLink-%s"][value="%s"]' % (key, val))
        pg.locator('dialog[open] button[type=submit]').first.click(); pg.wait_for_timeout(150)
        flat = json.dumps(saved_project(pg, fake))
        check(label in pg.inner_text('#main') and ('"%s": ["%s"]' % (key, val)) in flat, '%s links to another tool: %s' % (tool, label))
        errs8 += e
        ctx.close()
    ctx, pg, errs9 = new_page(browser, 'press-list', fake)
    open_sample(pg, fake)
    check("director's statement" in pg.inner_text('#kitText') and pg.is_enabled('#kitCopyBtn'), 'the press list shows what\'s in the press notes, ready to copy')
    ctx.close()
    check(not (errs + errs2 + errs3 + errs4 + errs5 + errs6 + errs7 + errs8 + errs9), 'no page errors %s' % (errs + errs2 + errs3 + errs4 + errs5 + errs6 + errs7 + errs8 + errs9))

def csv_rows(pg, btn='#csvBtn'):
    with pg.expect_download() as d:
        pg.click(btn)
    return list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))

def test_roundtrip(browser, fake):
    original = json.loads(sample)
    changed_by = []
    for name in TOOLS:
        ctx, pg, errs = new_page(browser, name, fake)
        open_sample(pg, fake)
        data = saved_project(pg, fake)
        stamp = ('savedBy', 'savedAt')
        if {k: v for k, v in data.items() if k not in stamp} != {k: v for k, v in original.items() if k not in stamp} or errs:
            changed_by.append(name)
        ctx.close()
    check(not changed_by, 'opening and saving the sample without changes keeps it as it was, in every tool %s' % changed_by)

def copy_with(**changes):
    d = json.loads(sample)
    for k, v in changes.items():
        if k == 'title':
            d['project']['title'] = v
        elif k == 'person':
            d['people'].append(v)
        elif k == 'openBy':
            d['openBy'] = v
    return json.dumps(d, indent=2) + '\n'

def choose_copy(pg, button, name, text):
    with pg.expect_file_chooser() as fc:
        pg.click(button)
    fc.value.set_files(files=[{'name': name, 'mimeType': 'application/json', 'buffer': text.encode()}])
    pg.wait_for_timeout(200)

def merged_result(pg, fake):
    if fake:
        pg.click('#oftMergeSave'); pg.wait_for_timeout(300)
        return json.loads(pg.evaluate('window.__file.text'))
    with pg.expect_download() as d:
        pg.click('#oftMergeSave')
    return json.loads(open(d.value.path(), encoding='utf-8').read())

def test_shared_file(browser, fake):
    newcomer = {'id': 'person-new-merge', 'name': 'Teodora Vance', 'roles': ['Editor']}
    ctx, pg, errs = new_page(browser, 'name-supers', fake)
    open_sample(pg, fake)
    check(pg.is_visible('#oftNameBtn') and pg.is_visible('#oftMergeBtn'), 'name and merge buttons sit with the file buttons')
    pg.click('#oftMergeBtn')
    check('The open file' in pg.inner_text('#oftMergeA'), 'merging starts from the open file')
    choose_copy(pg, '#oftMergeBBtn', 'other.oft.json', copy_with(person=newcomer))
    text = pg.inner_text('#oftMergeResult')
    check('Added in other.oft.json: Teodora Vance' in text and 'Nothing clashes' in text, 'a merge without conflicts lists what the other copy added')
    out = merged_result(pg, fake)
    check(any(p['id'] == 'person-new-merge' for p in out['people']) and out['project']['title'] == 'The River Keeps' and 'supers' in out, 'the merged file keeps both copies')
    pg.click('#oftMergeBtn')
    choose_copy(pg, '#oftMergeABtn', 'mine.oft.json', copy_with(title='Mine'))
    choose_copy(pg, '#oftMergeBBtn', 'theirs.oft.json', copy_with(title='Theirs', person=newcomer))
    text = pg.inner_text('#oftMergeResult')
    check('1 thing changed in both' in text and 'Mine' in text and 'Theirs' in text, 'a conflict shows both versions side by side')
    pg.check('.oft-conflict input[value="b"]')
    out = merged_result(pg, fake)
    check(out['project']['title'] == 'Theirs' and any(p['id'] == 'person-new-merge' for p in out['people']), 'the chosen version and the other copy\'s additions are saved')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()
    if not fake:
        return
    # Who changed what, and merging in the save-conflict warning
    ctx, pg, errs = new_page(browser, 'name-supers', fake, "localStorage.setItem('oft-user-name', 'Sam');")
    open_sample(pg, fake)
    pg.click('[data-edit="super-ruth"]')
    pg.fill('#f-title', 'Retired teacher, Riverside'); pg.click('#editorSubmit'); pg.wait_for_timeout(100)
    ext = json.loads(pg.evaluate('window.__file.text')); ext['project']['title'] = 'Renamed elsewhere'
    pg.evaluate('t => window.__file.text = t', json.dumps(ext, indent=2) + '\n')
    pg.click('#saveBtn'); pg.wait_for_timeout(300)
    check(pg.is_visible('#conflictDialog') and pg.is_visible('#conflictMergeBtn'), 'the save conflict offers to merge')
    pg.click('#conflictMergeBtn'); pg.wait_for_timeout(400)
    out = json.loads(pg.evaluate('window.__file.text'))
    ruth = next(e for e in out['supers']['entries'] if e['id'] == 'super-ruth')
    check(out['project']['title'] == 'Renamed elsewhere' and ruth['title'] == 'Retired teacher, Riverside', 'merging keeps your change and theirs')
    check(ruth.get('changedBy') == 'Sam' and ruth.get('changedAt') and not next(e for e in out['supers']['entries'] if e['id'] == 'super-daniel').get('changedBy'), 'only the changed record gets your name')
    pg.click('[data-edit="super-ruth"]'); pg.wait_for_timeout(100)
    check('Changed by Sam' in pg.inner_text('#editor'), 'the editor says who changed the record')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()
    # Someone else has it open
    since = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(minutes=20)).strftime('%Y-%m-%dT%H:%M:%S.000Z')
    old = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=9)).strftime('%Y-%m-%dT%H:%M:%S.000Z')
    busy = copy_with(openBy=[{'name': 'Ana', 'since': since, 'tool': 'budget'}, {'name': 'Old', 'since': old}])
    ctx, pg, errs = new_page(browser, 'name-supers', fake, "localStorage.setItem('oft-user-name', 'Sam'); window.__file.text = %s;" % json.dumps(busy))
    open_sample(pg, fake); pg.wait_for_timeout(300)
    check(pg.is_visible('#oftPresence') and 'Ana has had this file open since' in pg.inner_text('#oftPresence') and 'Old' not in pg.inner_text('#oftPresence'), 'warns when someone else has the file open, ignoring old notes')
    names = [p['name'] for p in json.loads(pg.evaluate('window.__file.text')).get('openBy', [])]
    check(names == ['Ana', 'Sam'], 'opening the file notes who has it open')
    pg.click('#saveBtn'); pg.wait_for_timeout(300)
    check(not pg.is_visible('#conflictDialog') and [p['name'] for p in json.loads(pg.evaluate('window.__file.text')).get('openBy', [])] == ['Ana'], 'saving clears your note and keeps theirs')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()
    # A conflicted copy next to the file
    copy = copy_with(person=newcomer)
    folder = """window.showDirectoryPicker = async () => ({name: 'River', kind: 'directory', queryPermission: async () => 'granted', resolve: async () => ['proj.oft.json'],
      values: async function* () { for (const [n, t] of [['proj.oft.json', window.__file.text], ["proj (Ana's conflicted copy).oft.json", %s], ['notes.json', '{}']]) yield {kind: 'file', name: n, getFile: async () => ({text: async () => t, name: n})}; }});""" % json.dumps(copy)
    ctx, pg, errs = new_page(browser, 'name-supers', fake, folder)
    open_sample(pg, fake)
    pg.click('#oftNameBtn'); pg.click('#oftFolderBtn'); pg.wait_for_timeout(300)
    pg.click('#oftSettingsCancel')
    check(pg.is_visible('#oftCopies') and "Ana's conflicted copy" in pg.inner_text('#oftCopies') and 'notes.json' not in pg.inner_text('#oftCopies'), 'finds a conflicted copy in the folder')
    pg.click('#oftCopiesBtn'); pg.wait_for_timeout(300)
    check('Teodora Vance' in pg.inner_text('#oftMergeResult'), 'merging the conflicted copy shows what it added')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_remember_file(browser, fake):
    import http.server, threading, functools
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass
    handler = functools.partial(Quiet, directory=str(root))
    srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = 'http://127.0.0.1:%d' % srv.server_address[1]
    real = """window.showOpenFilePicker = async () => { const d = await navigator.storage.getDirectory(); const h = await d.getFileHandle('river.oft.json', {create: true});
      const w = await h.createWritable(); await w.write(%s); await w.close(); return [h]; };""" % json.dumps(sample)
    context = browser.new_context()
    context.add_init_script(STUB_PRINT + (NO_PICKERS if FALLBACK else real))
    errs = []
    pg = context.new_page(); pg.on('pageerror', lambda e: errs.append(str(e)))
    pg.goto(base + '/tools/name-supers/index.html')
    if FALLBACK:
        pg.set_input_files('#fileInput', files=[{'name': 'river.oft.json', 'mimeType': 'application/json', 'buffer': sample.encode()}])
    else:
        pg.click('#openBtn')
    pg.wait_for_function("document.getElementById('filmMeta').textContent.trim() !== ''")
    pg.wait_for_timeout(300)
    pg.goto(base + '/tools/budget/index.html'); pg.wait_for_timeout(500)
    check('River' in pg.inner_text('#filmTitle') and not pg.is_visible('#oftReopen'), 'the next tool in the same tab opens the file without asking')
    # A new tab starts with nothing open.
    p2 = context.new_page(); p2.on('pageerror', lambda e: errs.append(str(e)))
    p2.goto(base + '/tools/budget/index.html'); p2.wait_for_timeout(500)
    if FALLBACK:
        check(not p2.is_visible('#oftReopen'), 'without the file picker API, tools don\'t offer to reopen the file')
    else:
        check(p2.is_visible('#oftReopen') and 'river.oft.json' in p2.inner_text('#oftReopen'), 'a tool in a new tab offers the file you had open')
        p2.click('#oftReopenBtn')
        p2.wait_for_function("document.getElementById('filmMeta').textContent.trim() !== ''")
        check('River' in p2.inner_text('#filmTitle') and not p2.is_visible('#oftReopen'), 'one click opens it')
        p3 = context.new_page(); p3.on('pageerror', lambda e: errs.append(str(e)))
        p3.goto(base + '/tools/gear-list/index.html'); p3.wait_for_timeout(500)
        p3.click('#oftForgetBtn'); p3.wait_for_timeout(200)
        p3.goto(base + '/tools/gear-list/index.html'); p3.wait_for_timeout(500)
        check(not p3.is_visible('#oftReopen'), 'forgetting the file stops the offer')
    check(not errs, 'no page errors %s' % errs)
    context.close(); srv.shutdown()

def test_browser_note(browser, fake):
    # Browsers that can't save back to the file say so, with the setting that lets you save over the same file.
    FF = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 14.0; rv:132.0) Gecko/20100101 Firefox/132.0'
    SAF = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15'
    c = browser.new_context(); p = c.new_page(); p.add_init_script("window.showSaveFilePicker = window.showSaveFilePicker || (async () => null);")
    p.goto('file://%s/tools/budget/index.html' % root); p.wait_for_timeout(300)
    check(not p.is_visible('#oftBrowser'), 'a browser that saves back to the file shows no note')
    p.goto('file://%s/index.html' % root); p.wait_for_timeout(200)
    check(not p.is_visible('#homeBrowser'), 'nor does the home page')
    c.close()
    for ua, words in [(FF, 'Always ask you where to save files'), (SAF, 'Ask for each download')]:
        c = browser.new_context(user_agent=ua); c.add_init_script(NO_PICKERS); p = c.new_page(); errs = []
        p.on('pageerror', lambda e: errs.append(str(e)))
        p.goto('file://%s/tools/budget/index.html' % root); p.wait_for_timeout(300)
        t = p.inner_text('#oftBrowser') if p.is_visible('#oftBrowser') else ''
        check('saves a new copy each time' in t and words in t and 'Chrome, Edge, Brave and Arc' in t, 'the tool says it saves copies, and how to keep one file (%s)' % words)
        p.click('#oftBrowserBtn')
        p.goto('file://%s/tools/call-sheet/index.html' % root); p.wait_for_timeout(300)
        check(not p.is_visible('#oftBrowser'), 'once dismissed, other tools don\'t show it again')
        p.goto('file://%s/index.html' % root); p.wait_for_timeout(200)
        check(p.is_visible('.start #homeBrowser') and words in p.inner_text('#homeBrowser'), 'the home page says so in the Start here box')
        check(not errs, 'no page errors %s' % errs)
        c.close()


def test_carry_project(browser, fake):
    # The open project goes with you from tool to tool and back to the home page, in the same tab, unsaved changes included.
    ctx = browser.new_context(accept_downloads=True, viewport={'width': 1280, 'height': 900})
    ctx.add_init_script(STUB_PRINT + NO_PICKERS)
    pg = ctx.new_page(); errs = []; dialogs = []
    pg.on('pageerror', lambda e: errs.append(str(e)))
    pg.on('dialog', lambda d: (dialogs.append(d.type), d.accept()))
    loaded = "document.getElementById('filmMeta').textContent.trim() !== ''"
    pg.goto('file://%s/index.html' % root)
    pg.set_input_files('#projectInput', files=[{'name': 'river.oft.json', 'mimeType': 'application/json', 'buffer': sample.encode()}])
    pg.wait_for_selector('#dashboard .needs')
    pg.click('#showTools'); pg.locator('#catalog .tool h4 a[href="tools/call-sheet/index.html"]').first.click()
    pg.wait_for_function(loaded)
    check('River' in pg.inner_text('#filmTitle') and 'river.oft.json' in pg.inner_text('#fileState'), 'a tool picked from the full list opens with the project')
    pg.click('#editProjectBtn'); pg.fill('#p-title', 'The River Keeps Going'); pg.click('#projectForm button[type=submit]')
    check('unsaved' in pg.inner_text('#fileState').lower(), 'a change in the tool is unsaved')
    pg.click('.home-link'); pg.wait_for_selector('#dashboard .needs')
    check(not dialogs, 'moving to the home page doesn\'t ask about leaving (%s)' % dialogs)
    check('The River Keeps Going' in pg.inner_text('#dashTitle') and "haven't saved" in pg.inner_text('#toast'), 'the home page shows the unsaved change and says so')
    pg.click('#showTools'); pg.locator('#catalog .tool h4 a[href="tools/budget/index.html"]').first.click()
    pg.wait_for_function(loaded)
    check('The River Keeps Going' in pg.inner_text('#filmTitle') and 'unsaved' in pg.inner_text('#fileState').lower(), 'the next tool has the change, still unsaved')
    with pg.expect_download() as d:
        pg.click('#saveBtn')
    check(json.loads(open(d.value.path(), encoding='utf-8').read())['project']['title'] == 'The River Keeps Going', 'saving there saves the change')
    pg.go_back(); pg.wait_for_selector('#dashboard .needs')
    pg.go_back(); pg.wait_for_function(loaded); pg.wait_for_timeout(300)
    check('The River Keeps Going' in pg.inner_text('#filmTitle') and 'unsaved' not in pg.inner_text('#fileState').lower(), 'going Back shows the saved project, not the older page')
    p2 = ctx.new_page(); p2.goto('file://%s/tools/budget/index.html' % root); p2.wait_for_timeout(500)
    check(p2.inner_text('#filmMeta').strip() == '', 'a new tab starts with no project open')
    p2.close()
    pg.goto('file://%s/index.html' % root); pg.wait_for_selector('#dashboard .needs')
    pg.click('#closeProject')
    pg.goto('file://%s/tools/call-sheet/index.html' % root); pg.wait_for_timeout(500)
    check(pg.inner_text('#filmMeta').strip() == '', 'closing the project on the home page closes it for the tools too')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()


def test_project_page(browser, fake):
    # With a project open, the home page is the project: the parts of the film down the side, nothing else.
    ctx = browser.new_context(viewport={'width': 1280, 'height': 900})
    ctx.add_init_script(NO_PICKERS)
    pg = ctx.new_page(); errs = []
    pg.on('pageerror', lambda e: errs.append(str(e)))
    pg.goto('file://%s/index.html' % root)
    catalog = set(pg.evaluate("[...document.querySelectorAll('#catalog .tool h4 a')].map(a => a.getAttribute('href'))"))
    pg.set_input_files('#projectInput', files=[{'name': 'river.oft.json', 'mimeType': 'application/json', 'buffer': sample.encode()}])
    pg.wait_for_selector('#dashboard .needs')
    names = pg.locator('.parts button > span:first-child').all_inner_texts()
    check(names == ['Overview', 'People', 'Places', 'Story', 'Schedule', 'Money', 'Clearances', 'Release'], 'the parts of the film are down the side, in order (%s)' % names)
    check(pg.get_attribute('.parts [data-part="overview"]', 'aria-current') == 'true' and pg.is_visible('.glance'), 'a project opens on Overview')
    check(not pg.is_visible('#catalog') and not pg.is_visible('#other') and not pg.is_visible('#help'), 'the project page has no tool list, "Other software" or "Help out"')
    nav = pg.locator('.bar nav > :visible:not(.nav-lang)').all_inner_texts()
    check(nav == ['river.oft.json', 'All tools'] and pg.is_visible('.bar #oftLang'), 'the top bar has only the file, All tools and the language menu (%s)' % nav)
    seen = []
    for part in ['people', 'places', 'story', 'schedule', 'money', 'clearances', 'release']:
        pg.click('.parts [data-part="%s"]' % part)
        check(pg.evaluate("document.activeElement.id") == 'partH', '%s: the part opens with its heading focused' % part)
        seen += pg.evaluate("[...document.querySelectorAll('#partBody .part-tools a')].map(a => a.getAttribute('href'))")
        flagged = pg.locator('#partBody .needs li').count()
        badge = pg.locator('.parts [data-part="%s"] .n' % part)
        check(flagged == (int(badge.inner_text()) if badge.count() else 0), '%s: the number beside it is what needs you there' % part)
    check(len(seen) == len(set(seen)) and set(seen) == catalog, 'every tool is in exactly one part')
    pg.click('.parts [data-part="people"]')
    rows = pg.locator('#partBody .part-list tbody tr').all_inner_texts()
    people = json.loads(sample)
    loose = [x for x in people['subjects'] if not x.get('personId')]
    check(len(rows) == len(people['people']) + len(loose) and any('Doris Kemp' in r and 'Subject' in r for r in rows), 'People lists everyone, subjects included')
    pg.click('.parts [data-part="places"]')
    check(pg.locator('#partBody .part-list tbody tr').count() == len(people['locations']) and 'Riverside levee' in pg.inner_text('#partBody'), 'Places lists every place')
    pg.click('.parts [data-part="money"]')
    pg.reload(); pg.wait_for_selector('#dashboard .parts')
    check(pg.get_attribute('.parts [data-part="money"]', 'aria-current') == 'true', 'coming back to the page keeps the part you were on')
    pg.click('#showTools')
    check(pg.is_visible('#catalog') and pg.is_visible('#other') and pg.is_visible('#navProject') and not pg.is_visible('#dashboard'), 'All tools shows the front door, with the project still open')
    pg.click('#navProject')
    check(pg.is_visible('.parts') and not pg.is_visible('#catalog'), 'and Your project comes back to it')
    pg.set_input_files('#projectInput', files=[{'name': 'river.oft.json', 'mimeType': 'application/json', 'buffer': sample.encode()}])
    pg.wait_for_selector('#dashboard .glance')
    check(pg.get_attribute('.parts [data-part="overview"]', 'aria-current') == 'true', 'opening a project again starts on Overview')
    pg.set_viewport_size({'width': 390, 'height': 844})
    check(horizontal_overflow(pg) <= 1, 'the project page fits at phone width')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()


def test_dashboard(browser, fake):
    ctx = browser.new_context(accept_downloads=True, viewport={'width': 1280, 'height': 900})
    ctx.add_init_script(STUB_PRINT + NO_PICKERS)
    pg = ctx.new_page(); errs = []
    pg.on('pageerror', lambda e: errs.append(str(e)))
    pg.goto('file://%s/index.html' % root)
    check(pg.is_visible('#openProject') and not pg.is_visible('#dashboard') and pg.is_visible('#tools'), 'before a file is open, the home page offers to open one and lists the tools')
    pg.set_input_files('#projectInput', files=[{'name': 'river.oft.json', 'mimeType': 'application/json', 'buffer': sample.encode()}])
    pg.wait_for_selector('#dashboard .needs')
    check('The River Keeps' in pg.inner_text('#dashTitle') and not pg.is_visible('#tools') and pg.is_visible('.glance'), 'opening the file shows the dashboard instead of the tool list')
    items = pg.eval_on_selector_all('#dashboard .needs a[data-tool]', 'els => els.map(a => [a.dataset.tool, a.textContent, a.getAttribute("href")])')
    by = lambda slug: [i for i in items if i[0] == slug]
    check(any('Daniel Okafor is on camera with no release' in i[1] for i in items) and any('hasn\'t paid' in i[1] for i in items), 'lists what needs you across tools')
    check(all(i[2].startswith('tools/%s/index.html#record=' % i[0]) for i in items), 'every item links to its tool, on the record')
    text = pg.inner_text('#dashboard')
    check('next 60 days' in text.lower() and 'revenue' in text.lower() and '140 of 500' in text, 'shows the next dates, revenue and impact against its target')
    # The calendar file
    pg.click('#calBtn')
    pg.uncheck('#oftCalDialog input[value="contacts"]')
    with pg.expect_download() as d:
        pg.click('#oftCalSave')
    ics = open(d.value.path(), encoding='utf-8').read()
    check(d.value.suggested_filename == 'the-river-keeps-dates.ics' and ics.startswith('BEGIN:VCALENDAR') and 'UID:grant-county-heritage-deadline@open-filmmaker-toolkit' in ics and 'From the Grant calendar' in ics, 'the calendar file has every date with a stable id and its tool')
    check('Follow up with Doris Kemp' not in ics and 'Shoot day' in ics, 'you can leave kinds of dates out')
    # A read-only summary
    pg.click('#summaryBtn')
    pg.check('#summaryParts input[value="budget"]')
    with pg.expect_download() as d:
        pg.click('#summaryForm button[type=submit]')
    html = open(d.value.path(), encoding='utf-8').read()
    check('Clearance status' in html and 'Budget and costs' in html and 'archives@example.org' not in html and 'Content-Security-Policy' in html and 'http' not in html.split('</head>')[1], 'the summary has the chosen parts, no contact details and no network requests')
    pg.click('#summaryBtn'); pg.check('#summaryForm input[value="contacts"]')
    with pg.expect_download() as d:
        pg.click('#summaryForm button[type=submit]')
    check('archives@example.org' in open(d.value.path(), encoding='utf-8').read(), 'private details are included only when chosen')
    # The flags match what each tool shows
    counts = {}
    for slug, sel, js in [('release-tracker', None, "document.querySelectorAll('.cov-line.is-missing, .cov-line.is-declined, .cov-line.is-expired').length"),
                          ('name-supers', None, "document.querySelectorAll('#missing [data-add]').length"),
                          ('qc-tracker', None, "+(document.getElementById('count').textContent.match(/(\\d+) open issue/) || [0, 0])[1]"),
                          ('festival-strategy', None, "+(document.getElementById('count').textContent.match(/(\\d+) premiere clash/) || [0, 0])[1]"),
                          ('contract-archive', None, "+(document.getElementById('count').textContent.match(/(\\d+) missing a signed copy/) || [0, 0])[1]")]:
        c2, p2, e2 = new_page(browser, slug, False)
        open_sample(p2, False)
        counts[slug] = p2.evaluate(js)
        c2.close()
    dash = {s: len(by(s)) for s in counts}
    dash['contract-archive'] = int(re.search(r'(\d+) signed agreement', ' '.join(i[1] for i in by('contract-archive')) or '0 signed agreement').group(1))
    check(counts == dash, 'the dashboard flags match each tool: %s vs %s' % (dash, counts))
    # Following an item opens the tool on that record, with the file
    pg.click('#dashboard a[href*="record=person-daniel-okafor"][data-tool="release-tracker"]')
    pg.wait_for_function("document.getElementById('filmMeta').textContent.trim() !== ''")
    pg.wait_for_timeout(300)
    check('River' in pg.inner_text('#filmTitle') and pg.evaluate("document.activeElement && document.activeElement.dataset.id") == 'person-daniel-okafor', 'the tool opens with the project, on that record')
    pg.goto('file://%s/index.html' % root); pg.wait_for_selector('#dashboard .needs')
    check(pg.is_visible('#dashboard') and 'Release tracker' in pg.inner_text('#dashboard .recent'), 'coming back shows the dashboard again, with the tools you used')
    pg.click('#showTools')
    check(pg.is_visible('#tools') and not pg.is_visible('#dashboard'), 'the tool list is one click away')
    pg.click('#navProject')
    pg.click('#closeProject')
    check(not pg.is_visible('#dashboard') and pg.is_visible('#tools'), 'closing the file shows the tool list again')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()
    for scheme, vp in [('light', PHONE), ('dark', {'width': 1280, 'height': 900})]:
        c = browser.new_context(viewport=vp, color_scheme=scheme); c.add_init_script(NO_PICKERS); p = c.new_page()
        p.goto('file://%s/index.html' % root)
        p.set_input_files('#projectInput', files=[{'name': 'river.oft.json', 'mimeType': 'application/json', 'buffer': sample.encode()}])
        p.wait_for_selector('#dashboard .needs')
        check(horizontal_overflow(p) <= 1, 'dashboard (%s): does not scroll sideways' % scheme)
        for k, (fg, bg) in p.evaluate(COLORS_JS).items():
            check(contrast(fg, bg) >= 4.5, 'dashboard (%s): %s text contrast %.1f:1' % (scheme, k, contrast(fg, bg)))
        c.close()

# shared code / the calendar button in a tool with dates
def test_tool_calendar(browser, fake):
    ctx, pg, errs = new_page(browser, 'grant-calendar', fake)
    open_sample(pg, fake)
    pg.click('#oftCalBtn')
    with pg.expect_download() as d:
        pg.click('#oftCalSave')
    ics = open(d.value.path(), encoding='utf-8').read()
    check('From the Festival submission tracker' in ics and 'From the Grant calendar' in ics, 'a tool with dates exports every date in the project')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

# Spreadsheet templates that list records, and so can be imported. The others are reports worked out from the project,
# and the stills library needs the images themselves.
REPORT_TEMPLATES = {'stills-library', 'contract-archive', 'final-cost-report', 'waterfall', 'rights-matrix', 'clearance-report', 'chain-of-title', 'budget-to-actuals', 'cash-flow', 'security-checklist', 'paper-edit'}

def test_service_imports(browser, fake):
    # Exports from submission platforms and funder databases, QC reports and hash manifests. The files are made up.
    ctx, pg, errs = new_page(browser, 'festival-submissions', fake)
    open_sample(pg, fake)
    n0 = len(json.loads(sample)['festivals'])
    import_csv(pg, 'platform-export.csv', 'Festival Name,Category,Submission Date,Deadline Date,Entry Fee,Judging Status,Notification Date,Event Start Date,City,Country,Website\n'
               'Lakeside Nonfiction Days,Feature Documentary,"Sep 2, 2026","Sep 15, 2026",$45.00,In Consideration,"Nov 30, 2026","Feb 4, 2027",Lakeside,United States,https://example.org/lakeside\n'
               'Northern Lights Doc Fest,Feature Documentary,2026-08-01,2026-08-20,30,Not Selected,2026-10-01,2026-12-01,Tromso,Norway,https://example.org/northern\n'
               'Prairie Screen,Feature Documentary,2026-07-10,2026-07-31,25,Official Selection,2026-09-15,2026-10-20,Prairie,Canada,https://example.org/prairie\n'
               'Riverbend Documentary Festival,Feature Documentary,,2027-01-15,60,Draft,,,,,\n')
    check(pg.locator('#oftImpMap .oft-unmatched').count() == 1 and '3 festivals to add, 1 row skipped' in pg.inner_text('#oftImpSummary') and 'already here' in pg.inner_text('#oftImpRows'),
          "matches a submission platform's columns and skips a festival already here (%s)" % pg.inner_text('#oftImpSummary'))
    pg.click('#oftImpAdd'); pg.wait_for_timeout(200)
    data = saved_project(pg, fake)
    fs = {f['name']: f for f in data['festivals']}
    lk = fs['Lakeside Nonfiction Days']
    check(len(data['festivals']) == n0 + 3 and lk['status'] == 'submitted' and lk['submittedOn'] == '2026-09-02' and lk['deadline'] == '2026-09-15' and lk['fee'] == 45 and lk['notifyDate'] == '2026-11-30'
          and lk['startDate'] == '2027-02-04' and fs['Northern Lights Doc Fest']['status'] == 'declined' and fs['Prairie Screen']['status'] == 'accepted', 'reads deadlines, dates and status from the export')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

    ctx, pg, errs = new_page(browser, 'grant-calendar', fake)
    open_sample(pg, fake)
    import_csv(pg, 'funders.csv', 'Grantmaker Name,Opportunity Title,Application Deadline,Award Amount,Eligibility Requirements,Website,Fields of Interest\n'
               'Lakeshore Arts Trust,Media Fund,03/01/2027,"$5,000 - $20,000",Independent producers,https://example.org/lakeshore,Documentary; environment\n')
    check(pg.locator('#oftImpMap .oft-unmatched').count() == 0 and '1 grant to add' in pg.inner_text('#oftImpSummary'), "matches a funder database's columns (%s)" % pg.inner_text('#oftImpSummary'))
    pg.click('#oftImpAdd'); pg.wait_for_timeout(200)
    data = saved_project(pg, fake)
    g = next(x for x in data['grants'] if x['funder'] == 'Lakeshore Arts Trust')
    check(g['program'] == 'Media Fund' and g['deadline'] == '2027-03-01' and g['amount'] == '$5,000 - $20,000' and g['status'] == 'researching' and g['notes'] == 'Documentary; environment', 'adds the grant to research')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

    ctx, pg, errs = new_page(browser, 'qc-tracker', fake)
    open_sample(pg, fake)
    report = ('Clearframe QC (fictional) report\nProgram: The River Keeps v2 master\n\n'
              '00:01:10:05 - 00:01:10:09  Video  Major  Dropped frame\n'
              '00:12:00:00\tAudio\tWarning\tLoudness -22 LUFS, spec is -24\n'
              '01:02:03:04 Minor Captions Caption overlaps lower third\n'
              'Overall: FAIL\n')
    import_csv(pg, 'clearframe-qc.txt', report)
    check('3 issues to add' in pg.inner_text('#oftImpSummary') and pg.locator('#oftImpMap .oft-unmatched').count() == 0, 'reads a plain text QC report (%s)' % pg.inner_text('#oftImpSummary'))
    pg.click('#oftImpAdd'); pg.wait_for_timeout(200)
    import_csv(pg, 'qc.csv', 'TC In,TC Out,Grade,Category,Description,Notes\n01:00:05:00,01:00:06:00,FYI,Luma,Brief flash over legal,Within spec\n')
    check('1 issue to add' in pg.inner_text('#oftImpSummary') and pg.locator('#oftImpMap .oft-unmatched').count() == 0, "matches a QC house's spreadsheet columns")
    pg.click('#oftImpAdd'); pg.wait_for_timeout(200)
    data = saved_project(pg, fake)
    iss = {i['description']: i for r in data['qc']['reports'] for i in arr_(r.get('issues'))}
    d = iss.get('Dropped frame', {})
    check(d.get('tc') == '00:01:10:05' and d.get('tcOut') == '00:01:10:09' and d.get('severity') == 'major' and d.get('area') == 'picture'
          and iss.get('Loudness -22 LUFS, spec is -24', {}).get('severity') == 'minor' and iss.get('Loudness -22 LUFS, spec is -24', {}).get('area') == 'sound'
          and iss.get('Caption overlaps lower third', {}).get('area') == 'captions' and iss.get('Brief flash over legal', {}).get('severity') == 'note' and iss['Brief flash over legal'].get('area') == 'picture',
          'issues keep their timecodes, severity and area (%s)' % list(iss)[-4:])
    check(any(r.get('vendor') == 'clearframe-qc' for r in data['qc']['reports']), 'the text report becomes a report named after the file')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

    ctx, pg, errs = new_page(browser, 'archive-log', fake)
    open_sample(pg, fake)
    pg.click('#addBtn')
    pg.select_option('#f-asset', 'asset-card-a001')
    pg.fill('#f-copyLabel', 'LTO tape 1'); pg.fill('#f-location', 'Vault')
    with pg.expect_file_chooser() as fc:
        pg.click('#hashFileBtn')
    fc.value.set_files(files=[{'name': 'A001.mhl', 'mimeType': 'text/xml', 'buffer': b'<?xml version="1.0"?>\n<hashlist version="1.1"><hash><file>A001/clip001.mov</file><size>10</size><xxhash64be>0123456789abcdef</xxhash64be></hash><hash><file>A001/clip002.mov</file><xxhash64be>fedcba9876543210</xxhash64be></hash></hashlist>\n'}])
    pg.wait_for_timeout(200)
    check(pg.inner_text('#hashSummary') == '2 files with xxHash64 hashes, from A001.mhl.' and 'clip002' in pg.input_value('#f-hashList'), 'loads an MHL manifest (%s)' % pg.inner_text('#hashSummary'))
    pg.fill('#f-hashList', 'd41d8cd98f00b204e9800998ecf8427e  A001/clip001.mov\n0cc175b9c0f1b6a831c399e269772661 *A001/clip002.mov\n')
    check(pg.inner_text('#hashSummary') == '2 files with MD5 hashes.', 'reads a pasted md5sum list')
    pg.fill('#f-hashList', 'SHA256 (A001/clip001.mov) = ' + 'a' * 64 + '\n')
    check(pg.inner_text('#hashSummary') == '1 file with SHA-256 hashes.', 'reads the BSD form')
    with pg.expect_file_chooser() as fc:
        pg.click('#hashFileBtn')
    fc.value.set_files(files=[{'name': 'A001.xxh64', 'mimeType': 'text/plain', 'buffer': b'0123456789abcdef  A001/clip001.mov\nfedcba9876543210  A001/clip002.mov\naaaaaaaaaaaaaaaa  A001/clip003.mov\n'}])
    pg.wait_for_timeout(200)
    check(pg.inner_text('#hashSummary') == '3 files with xxHash64 hashes, from A001.xxh64.', 'loads an xxHash manifest')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    check('3 files with xxHash64 hashes' in pg.inner_text('#rows'), 'the list says what the manifest holds')
    data = saved_project(pg, fake)
    c = next(c for a in data['assets'] if a['id'] == 'asset-card-a001' for c in a.get('archiveCopies', []) if c.get('copyLabel') == 'LTO tape 1')
    check(c['hashCount'] == 3 and c['hashAlgorithm'] == 'xxHash64' and c['manifestFile'] == 'A001.xxh64' and 'clip003' in c['hashList'], 'saves the manifest with the copy')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

    ctx, pg, errs = new_page(browser, 'budget', fake)
    open_sample(pg, fake)
    other = ('Acct,Description,Amount,Units,X,Rate,Subtotal,Total,Fringes\n,ABOVE THE LINE,,,,,,,\n1100,STORY & RIGHTS,,,,,,,\n,Option payment,1,Flat,1,"2,500.00","2,500.00",,\n'
             ',Writer,10,Weeks,1,"1,200.00","12,000.00",,"FICA, WGA 15%"\n,Total Account 1100,,,,,,"14,500.00",\n,Total Above-the-Line,,,,,,"14,500.00",\n,PRODUCTION,,,,,,,\n2000,CAMERA,,,,,,,\n'
             ',Camera package,12,Days,1,650,7800,,Payroll taxes\n,Expendables,,,,,500,,\n,See vendor quote,,,,,,,\n,OTHER,,,,,,,\n7700,INSURANCE,,,,,,,\n,Production package,1,Flat,1,3200,3200,,\n,GRAND TOTAL,,,,,,"26,000",\n')
    import_csv(pg, 'other-program.csv', other)
    notes = pg.inner_text('#oftImpNotes')
    check('5 lines to add' in pg.inner_text('#oftImpSummary') and pg.locator('#oftImpMap .oft-unmatched').count() == 0, "reads another budgeting program's export (%s)" % pg.inner_text('#oftImpSummary'))
    check('"See vendor quote": no amount or rate' in notes and '3 total rows' in notes and 'FICA, WGA' in notes, 'lists what it left out and the fringes it adds (%s)' % notes)
    pg.click('#oftImpAdd'); pg.wait_for_timeout(200)
    data = saved_project(pg, fake)
    b = data['budget']
    fr = {f['name']: f for f in b['fringes']}
    acc = {a['code']: a for a in b['accounts']}
    lines = {l['description']: l for l in b['lines']}
    w = lines['Writer']
    check(fr['FICA']['percent'] == 0 and fr['WGA']['percent'] == 15 and w['fringeIds'] == [fr['FICA']['id'], fr['WGA']['id']] and w['quantity'] == 10 and w['rate'] == 1200 and w['accountId'] == acc['1100']['id'],
          'lines go into their accounts, with fringes mapped by name')
    check(acc['7700']['name'] == 'INSURANCE' and acc['7700']['section'] == 'other' and lines['Expendables']['rate'] == 500 and lines['Expendables']['unit'] == 'Allow' and lines['Camera package']['fringeId'] == 'fringe-payroll',
          'a new account takes its section, and an amount with no rate is an allowance')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()


def arr_(v):
    return v if isinstance(v, list) else []


def import_csv(pg, name, text):
    pg.click('#oftImportBtn')
    pg.set_input_files('#oftImpInput', files=[{'name': name, 'mimeType': 'text/csv', 'buffer': text.encode('utf-8')}])
    pg.wait_for_timeout(150)

def test_imports(browser, fake):
    for name, template in TEMPLATE_EXPORTS:
        if name in REPORT_TEMPLATES:
            continue
        ctx, pg, errs = new_page(browser, name, fake)
        open_sample(pg, fake)
        with pg.expect_download() as d:
            pg.click('#csvBtn')
        exported = open(d.value.path(), encoding='utf-8-sig').read()
        rows = list(csv.reader(io.StringIO(exported)))
        pg.click('#newBtn'); pg.wait_for_timeout(100)
        pg.evaluate("document.querySelectorAll('dialog[open]').forEach(d => d.close())")
        head = (root / 'templates' / template).read_text(encoding='utf-8-sig')
        import_csv(pg, template, head)
        unmatched = pg.locator('#oftImpMap .oft-unmatched').count()
        check(unmatched == 0 and pg.is_disabled('#oftImpAdd'), '%s: its template imports without any matching (%d not matched)' % (name, unmatched))
        pg.click('#oftImpCancel')
        import_csv(pg, 'export.csv', exported)
        summary = pg.inner_text('#oftImpSummary')
        n = int(re.match(r'(\d+)', summary).group(1)) if re.match(r'(\d+)', summary) else 0
        pg.click('#oftImpAdd'); pg.wait_for_timeout(200)
        with pg.expect_download() as d:
            pg.click('#csvBtn')
        again = list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
        first = {r[0] for r in rows[1:] if r and r[0]}
        check(n >= 1 and len(again) > 1 and (not first or {r[0] for r in again[1:] if r} & first), '%s: imports its own export (%d rows to add, %d exported again)' % (name, n, len(again) - 1))
        check(not errs, 'no page errors %s' % errs)
        ctx.close()
    # Problems per row, matching by hand, remembering it, and never changing what's there
    ctx, pg, errs = new_page(browser, 'subject-tracker', fake)
    open_sample(pg, fake)
    before = json.loads(sample)['subjects']
    import_csv(pg, 'contacts.csv', 'Full name,Access,Next follow-up\nIrene Walsh,Agreed,2026-12-01\nTomas Reyes,Somewhere,next spring\n,Agreed,2026-12-02\n')
    check(pg.locator('#oftImpMap .oft-unmatched').count() == 1, 'a column with another name is flagged for matching')
    pg.select_option('#oftImpMap select[data-col="0"]', 'Name'); pg.wait_for_timeout(100)
    rowtext = pg.inner_text('#oftImpRows')
    check('2 subjects to add, 1 row skipped' in pg.inner_text('#oftImpSummary') and 'next spring" isn\'t a date' in rowtext and 'Somewhere" isn\'t one of' in rowtext and 'No name' in rowtext, 'problems are shown per row before anything is added')
    pg.click('#oftImpAdd'); pg.wait_for_timeout(200)
    check('Irene Walsh' in pg.inner_text('main') and 'Tomas Reyes' in pg.inner_text('main'), 'adds the rows')
    import_csv(pg, 'contacts.csv', 'Full name,Access\nAnother Person,Agreed\n')
    check(pg.input_value('#oftImpMap select[data-col="0"]') == 'Name', 'matching by hand is remembered for next time')
    pg.click('#oftImpCancel')
    if fake:
        pg.click('#saveBtn'); pg.wait_for_timeout(300)
        saved = json.loads(pg.evaluate('window.__file.text'))
    else:
        with pg.expect_download() as d:
            pg.click('#saveBtn')
        saved = json.loads(open(d.value.path(), encoding='utf-8').read())
    check(saved['subjects'][:len(before)] == before and len(saved['subjects']) == len(before) + 2, 'importing never changes or removes existing records')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def money_sample():
    d = json.loads(sample)
    d['project']['exchangeRates'] = [{'currency': 'EUR', 'rate': 1.1}, {'currency': 'EUR', 'rate': 1.2, 'date': '2026-05-01'}]
    d['budget']['fringes'].append({'id': 'fringe-health', 'name': 'Health plan', 'percent': 10, 'cap': 1000})
    for l in d['budget']['lines']:
        if l['id'] == 'line-1000-0': l['currency'] = 'EUR'
        if l['id'] == 'line-1000-1': l['fringeId'] = 'fringe-payroll'; l['fringeIds'] = ['fringe-payroll', 'fringe-health']
    for e in d['expenses']:
        if e['id'] == 'expense-gas': e['currency'] = 'EUR'
    d['financePlan']['sources'].append({'id': 'source-coprod', 'name': 'Co-producer in Ireland', 'kind': 'equity', 'status': 'confirmed', 'amount': 10000, 'currency': 'EUR', 'payments': [{'date': '2026-06-01', 'amount': 10000}]})
    return json.dumps(d, indent=2) + '\n'

def open_text(pg, fake, text):
    if fake:
        pg.evaluate('t => window.__file.text = t', text); pg.click('#openBtn')
    else:
        pg.set_input_files('#fileInput', files=[{'name': 'proj.oft.json', 'mimeType': 'application/json', 'buffer': text.encode()}])
    pg.wait_for_function("document.getElementById('filmMeta').textContent.trim() !== ''")

def xlsx_cells(path):
    # The cells of the first sheet of an .xlsx file, as text, without a spreadsheet library.
    import zipfile, xml.etree.ElementTree as ET
    ns = {'m': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
    z = zipfile.ZipFile(path)
    shared = [''.join(t.text or '' for t in si.iter('{%s}t' % ns['m'])) for si in ET.fromstring(z.read('xl/sharedStrings.xml')).findall('m:si', ns)] if 'xl/sharedStrings.xml' in z.namelist() else []
    out = {}
    for c in ET.fromstring(z.read('xl/worksheets/sheet1.xml')).iter('{%s}c' % ns['m']):
        if c.get('t') == 'inlineStr':
            out[c.get('r')] = ''.join(t.text or '' for t in c.iter('{%s}t' % ns['m']))
        elif c.find('m:v', ns) is not None:
            v = c.find('m:v', ns).text
            out[c.get('r')] = shared[int(v)] if c.get('t') == 's' else v
    return out


def csv_of(pg, btn='#csvBtn'):
    with pg.expect_download() as d:
        pg.click(btn)
    return list(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))

# money / several currencies, fringes with caps, several rates in a deal memo
def test_money(browser, fake):
    text = money_sample()
    ctx, pg, errs = new_page(browser, 'budget', fake)
    open_text(pg, fake, text)
    tot = lambda lid: pg.inner_text('[data-line="%s"] [data-tot]' % lid)
    check('$3,850.00' in tot('line-1000-0') and '3,500.00' in tot('line-1000-0'), 'a line in euros converts at the fixed rate and shows the euros')
    check('$2,788.00' in tot('line-1000-1') and 'fringes' in tot('line-1000-1'), 'a line with two fringes, one capped, adds both')
    check('1 EUR = 1.1 USD' in pg.inner_text('#oftRatesNote'), 'the page says which rates the totals use')
    pg.click('[data-line="line-1100-2"] [data-moreline]')
    pg.fill('#l-currency', 'gbp'); pg.click('#lineForm button[type=submit]'); pg.wait_for_timeout(150)
    check("no exchange rate for GBP" in pg.inner_text('#oftRatesNote'), 'a currency with no rate is named, and counted as it is')
    pg.click('#oftRatesBtn'); pg.click('#oftRateAdd')
    pg.locator('#oftRateRows .oft-rate').last.locator('.oft-rate-cur').fill('GBP'); pg.locator('#oftRateRows .oft-rate').last.locator('.oft-rate-val').fill('1.25')
    pg.click('#oftRatesForm button[type=submit]'); pg.wait_for_timeout(150)
    check('1 GBP = 1.25 USD' in pg.inner_text('#oftRatesNote'), 'rates are typed in and used')
    rows = csv_of(pg)
    check(rows[0][-1] == 'Currency' and any(r[3] == 'Archive research' and r[-1] == 'EUR' for r in rows) and any('Payroll taxes 12%; Health plan 10%' in r for r in rows), 'the CSV has each line\'s currency and fringes')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()
    ctx, pg, errs = new_page(browser, 'budget-to-actuals', fake)
    open_text(pg, fake, text)
    rows = csv_of(pg)
    check(any(r[2] == 'Mileage' and r[4] in ('74.88', '74.88') for r in rows) and any(r[2] == 'Archive research' and r[3] == '3850.00' for r in rows) and any(r[2] == 'Research trips' and r[3] == '2788.00' for r in rows),
          'budget-to-actuals converts expenses at the rate for their date, and counts both fringes')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()
    ctx, pg, errs = new_page(browser, 'final-cost-report', fake)
    open_text(pg, fake, text)
    pg.select_option('#layout', 'line') if pg.locator('#layout').count() else None
    check('1 EUR = 1.1 USD' in pg.inner_text('#oftRatesNote'), 'the final cost report says which rates it used')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()
    ctx, pg, errs = new_page(browser, 'finance-plan', fake)
    open_text(pg, fake, text)
    row = pg.inner_text('[data-id="source-coprod"]')
    check('$11,000' in row and '10,000' in row, 'a source in euros counts in dollars and shows the euros')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()
    # Several rates in one deal memo, each on its own budget line
    ctx, pg, errs = new_page(browser, 'deal-memos', fake)
    open_sample(pg, fake)
    pg.click('[data-edit="contract-deal-teo"]')
    pg.click('#addRateBtn')
    row = pg.locator('#rateRows .rate-row').last
    row.locator('.r-label').fill('Prep days'); row.locator('.r-rate').fill('500'); row.locator('.r-qty').fill('3')
    pg.wait_for_timeout(100)
    check('$24,000' in pg.input_value('#f-total') or '24,000' in pg.input_value('#f-total'), 'the total adds the other rates')
    if pg.locator('#f-account').count() and pg.locator('#f-account option[value="account-2000"]').count():
        pg.select_option('#f-account', 'account-2000')
    pg.click('#editorForm button[type=submit]'); pg.wait_for_timeout(300)
    if fake:
        pg.click('#saveBtn'); pg.wait_for_timeout(300); data = json.loads(pg.evaluate('window.__file.text'))
    else:
        with pg.expect_download() as d:
            pg.click('#saveBtn')
        data = json.loads(open(d.value.path(), encoding='utf-8').read())
    teo = next(c for c in data['contracts'] if c['id'] == 'contract-deal-teo')
    prep = next((l for l in data['budget']['lines'] if l['id'] == teo['rates'][0].get('budgetLineId')), None)
    check(prep is not None and prep['rate'] == 500 and prep['quantity'] == 3 and 'Prep days' in prep['description'], 'another rate goes on its own budget line')
    rows = csv_of(pg)
    oi = rows[0].index('Other rates') if 'Other rates' in rows[0] else -1
    check(oi >= 0 and any('Prep days: $500 a day × 3' in r[oi] for r in rows), 'the CSV lists the other rates')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

# waterfall / pari passu, corridors and interest, against a worked example
def test_waterfall_pools(browser, fake):
    d = json.loads(sample)
    start = (datetime.date.today() - datetime.timedelta(days=731)).isoformat()
    d['waterfall'] = {'pools': [{'id': 'pool-na', 'name': 'North America', 'territories': ['United States', 'Canada']}, {'id': 'pool-row', 'name': 'Rest of world', 'territories': ['France', 'Germany']}],
        'tiers': [{'id': 't-fee', 'name': 'Sales fee', 'kind': 'gross', 'percent': 15, 'party': 'Sales agent'},
            {'id': 't-exp', 'name': 'Sales expenses', 'kind': 'fixed', 'amount': 20000, 'party': 'Sales agent', 'byPool': {'pool-na': 10000, 'pool-row': 10000}},
            {'id': 't-loan', 'name': 'Gap loan', 'kind': 'fixed', 'amount': 50000, 'party': 'Lender', 'interest': 10, 'interestFrom': start, 'compound': 'yearly'},
            {'id': 't-net', 'name': 'Net profits', 'kind': 'split', 'splits': [{'party': 'Producers', 'share': 100}]}], 'scenarios': []}
    d['revenueStatements'] = [{'id': 'st-us', 'source': 'US distributor', 'territory': 'United States', 'gross': 100000}, {'id': 'st-fr', 'source': 'French distributor', 'territory': 'France', 'gross': 5000}]
    ctx, pg, errs = new_page(browser, 'waterfall', fake)
    open_text(pg, fake, json.dumps(d, indent=2))
    pg.select_option('#scenSel', 'actual'); pg.wait_for_timeout(100)
    r = pg.inner_text('#results')
    check('Rest of world: $4,250.00 of $10,000.00, $5,750.00 short, not made up from the other pools' in r and 'North America: $10,000.00 of $10,000.00' in r and '$5,750.00 still owed' in pg.inner_text('[data-id="t-exp"]'), 'without cross-collateralization, each pool recoups only from its own revenue')
    loan = 50000 * (1.1 ** (731 / 365.25) - 1)
    check(('Includes $%s interest, compounded yearly' % format(round(loan, 2), ',.2f')) in r or ('Includes $%s interest, compounded yearly' % format(round(loan, 2) + 0.01, ',.2f')) in r, 'compound interest, with how much (%s)' % round(loan, 2))
    pg.click('[data-edit="t-exp"]'); pg.check('#f-crossed'); pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    r = pg.inner_text('#results')
    check("Cross-collateralized: Rest of world's shortfall of $5,750.00 made up from North America" in r and 'still owed' not in pg.inner_text('[data-id="t-exp"]'), 'cross-collateralized, one pool makes up the shortfall in another')
    pg.select_option('#scenSel', ''); pg.fill('#try-pool-na', '40000'); pg.fill('#try-pool-row', '60000'); pg.wait_for_timeout(100)
    check('$100,000.00' in pg.inner_text('#results'), 'tries an amount for each pool')
    pg.click('#poolAdd'); pg.fill('#pools .pool:last-child .pl-name', 'Asia'); pg.locator('#pools .pool:last-child .pl-name').dispatch_event('change'); pg.wait_for_timeout(100)
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    rep = pg.inner_text('#report')
    check('compounded yearly' in rep and 'cross-collateralized' in rep, 'the printed summary explains both')
    data = saved_project(pg, fake)
    w = data['waterfall']
    check(w['tiers'][1]['crossed'] is True and w['tiers'][1]['byPool'] == {'pool-na': 10000, 'pool-row': 10000} and w['tiers'][2]['compound'] == 'yearly' and w['pools'][2]['name'] == 'Asia', 'saves pools, cross-collateralization and compounding')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_waterfall_terms(browser, fake):
    d = json.loads(sample)
    start = (datetime.date.today() - datetime.timedelta(days=731)).isoformat()
    d['waterfall'] = {'tiers': [
        {'id': 't-corr', 'name': 'Investor corridor', 'kind': 'corridor', 'percent': 10, 'party': 'Investors'},
        {'id': 't-fee', 'name': 'Sales fee', 'kind': 'gross', 'percent': 15, 'party': 'Sales agent'},
        {'id': 't-eq', 'name': 'Equity', 'kind': 'pari', 'parties': [{'party': 'Equity A', 'amount': 60000}, {'party': 'Equity B', 'amount': 40000}]},
        {'id': 't-loan', 'name': 'Gap loan', 'kind': 'fixed', 'amount': 50000, 'party': 'Lender', 'interest': 10, 'interestFrom': start},
        {'id': 't-net', 'name': 'Net profits', 'kind': 'split', 'splits': [{'party': 'Investors', 'share': 50}, {'party': 'Producers', 'share': 50}]}],
        'scenarios': [{'id': 's-300', 'name': 'Worked example', 'gross': 300000}, {'id': 's-120', 'name': 'Short', 'gross': 120000}]}
    d['revenueStatements'] = []
    ctx, pg, errs = new_page(browser, 'waterfall', fake)
    open_text(pg, fake, json.dumps(d, indent=2))
    rows = csv_of(pg)
    paid = lambda scen, party: round(sum(float(r[4]) for r in rows[1:] if r[0] == scen and r[3] == party), 2)
    loan = round(50000 + 50000 * 0.10 * 731 / 365.25, 2)
    split = round((300000 * 0.75 - 100000 - loan) / 2, 2)
    check(paid('Worked example', 'Sales agent') == 45000 and paid('Worked example', 'Equity A') == 60000 and paid('Worked example', 'Equity B') == 40000,
          'corridor off the gross, fee off the top, then equity pari passu pro rata')
    check(abs(paid('Worked example', 'Lender') - loan) < 0.02 and abs(paid('Worked example', 'Producers') - split) < 0.02 and abs(paid('Worked example', 'Investors') - (30000 + split)) < 0.02,
          'the loan earns simple interest, and the corridor is paid alongside the split (%s, %s)' % (paid('Worked example', 'Lender'), paid('Worked example', 'Investors')))
    check(paid('Short', 'Equity A') == 54000 and paid('Short', 'Equity B') == 36000 and paid('Short', 'Lender') == 0, 'short of recoupment, pari passu parties share pro rata')
    be = math.ceil((100000 + loan) / 0.75)
    check(('$%s' % format(be, ',')) in pg.inner_text('#breakeven') or ('$%s' % format(be + 1, ',')) in pg.inner_text('#breakeven'), 'the break-even counts the corridor, the pari passu tier and interest (%s)' % pg.inner_text('#breakeven'))
    pg.click('[data-edit="t-eq"]'); pg.select_option('#f-shareby', 'share')
    pg.fill('#sp-s-0', '50'); pg.fill('#sp-s-1', '50'); pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    rows = csv_of(pg)
    check(paid('Short', 'Equity A') == 50000 and paid('Short', 'Equity B') == 40000, 'by set shares, a party paid in full passes the rest to the others')
    pg.evaluate('renderReport()') if False else None
    pg.click('#printBtn'); pg.wait_for_timeout(200)
    rep = pg.inner_text('#report')
    check('Pari passu' in rep and 'alongside the tiers' in rep and 'simple interest' in rep, 'the printed summary explains all three')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def saved_json(pg, fake):
    if fake:
        pg.click('#saveBtn'); pg.wait_for_timeout(300)
        return json.loads(pg.evaluate('window.__file.text'))
    with pg.expect_download() as d:
        pg.click('#saveBtn')
    return json.loads(open(d.value.path(), encoding='utf-8').read())

def pick_file(pg, button, name, data):
    with pg.expect_file_chooser() as fc:
        pg.click(button)
    fc.value.set_files(files=[{'name': name, 'mimeType': 'text/plain', 'buffer': data}])
    pg.wait_for_timeout(250)

RESOLVE_MARKERS = """TITLE: Supers
FCM: NON-DROP FRAME

001  001      V     C        01:02:20:00 01:02:20:01 01:02:20:00 01:02:20:01
 |C:ResolveColorBlue |M:Ruth Hammond - Retired schoolteacher, Riverside |D:1
002  001      V     C        01:10:00:00 01:10:00:01 01:10:00:00 01:10:00:01
 |C:ResolveColorBlue |M:Marcus Bell - Levee engineer |D:1
"""
PREMIERE_MARKERS = 'Marker Name\tDescription\tIn\tOut\tDuration\tMarker Type\n1M5 Muddy Water Hymn\t\t00:11:05:00\t00:12:40:00\t00:01:35:00\tComment\nRiver Song\t\t00:20:00:00\t00:21:00:00\t00:01:00:00\tComment\n'
LOCK_EDL = """TITLE: Locked cut
FCM: NON-DROP FRAME

001  A001     V     C        08:04:20:00 08:04:30:00 01:00:00:00 01:00:10:00
* FROM CLIP NAME: A001C001.mov
002  RCHS14   V     C        00:12:30:00 00:12:44:00 01:00:10:00 01:00:24:00
* FROM CLIP NAME: RCHS-license-2026-03.pdf
003  NEWS     V     C        00:00:00:00 00:00:05:00 01:00:24:00 01:00:29:00
* FROM CLIP NAME: newsreel_1966.mov
004  NEWS     A     C        00:00:00:00 00:00:05:00 01:00:24:00 01:00:29:00
* FROM CLIP NAME: newsreel_1966.mov
"""

# edit imports / transcripts, markers and edit lists
def test_edit_imports(browser, fake):
    vtt = 'WEBVTT\n\n00:00:01.000 --> 00:00:04.000\n<v Lena Ward>What do you remember about the night?\n\n00:00:05.000 --> 00:00:12.500\n<v Ruth Hammond>The water came up the stairs before anyone woke.\n'
    ctx, pg, errs = new_page(browser, 'interview-log', fake)
    open_sample(pg, fake)
    pg.click('[data-edit="interview-daniel"]')
    check(pg.locator('#trList li').count() > 3 and 'Replace the transcript' in pg.inner_text('#trImportBtn'), 'an interview shows the transcript the paper edit already has')
    pg.click('#editorCancel') if pg.locator('#editorCancel').count() else pg.keyboard.press('Escape')
    pg.evaluate("document.querySelectorAll('dialog[open]').forEach(d => d.close())")
    pg.click('[data-edit="interview-ruth"]')
    pick_file(pg, '#trImportBtn', 'ruth.vtt', vtt.encode())
    check(pg.locator('#trList li').count() == 2 and '00:00:05' in pg.inner_text('#trList') and 'Ruth Hammond:' in pg.inner_text('#trList'), 'imports a WebVTT transcript with its timecodes and speakers')
    pg.click('#trList li:nth-child(2) [data-mark]'); pg.wait_for_timeout(100)
    check(pg.locator('#trList li:nth-child(2) [data-mark]').is_disabled(), 'marks a moment from the transcript')
    pg.click('#editorSubmit'); pg.wait_for_timeout(200)
    data = saved_json(pg, fake)
    ruth = next(i for i in data['interviews'] if i['id'] == 'interview-ruth')
    tr = next((t for t in data['paperEdit']['transcripts'] if t.get('interviewId') == 'interview-ruth'), None)
    check(tr is not None and len(tr['segments']) == 2 and tr['segments'][1]['speaker'] == 'Ruth Hammond' and tr['segments'][1]['start'] == 5, 'the transcript is kept where the paper edit reads it')
    check(any(m.get('tc') == '00:00:05' and m.get('segmentId') == tr['segments'][1]['id'] for m in ruth.get('moments', [])), 'the marked moment has its timecode and points to the passage')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()
    ctx, pg, errs = new_page(browser, 'paper-edit', fake)
    open_text(pg, fake, json.dumps(data, indent=2))
    check(any('Ruth Hammond' in o for o in pg.locator('#tSel option').all_inner_texts()), 'the paper edit has the transcript without importing it again')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()
    # Supers from Resolve markers
    ctx, pg, errs = new_page(browser, 'name-supers', fake)
    open_sample(pg, fake)
    pick_file(pg, '#markersBtn', 'supers.edl', RESOLVE_MARKERS.encode())
    rev = pg.inner_text('#oftReviewList')
    check('Moves from 01:02:14:08 to 01:02:20:00' in rev and 'Marcus Bell' in rev and 'Matched to someone in the project' in rev and 'Not in this file' in rev, 'markers show what changes before anything is applied')
    pg.click('#oftReviewApply'); pg.wait_for_timeout(200)
    data = saved_json(pg, fake)
    es = data['supers']['entries']
    check(next(e for e in es if e['id'] == 'super-ruth')['firstAppears'] == '01:02:20:00' and any(e.get('personId') == 'person-marcus-bell' and e['firstAppears'] == '01:10:00:00' and e.get('title') == 'Levee engineer' for e in es) and len(es) >= 4,
          'applies the markers, matching names to people, and keeps supers that weren\'t in the file')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()
    # Music cue timings from Premiere markers (UTF-16)
    ctx, pg, errs = new_page(browser, 'music-cue-sheet', fake)
    open_sample(pg, fake)
    pick_file(pg, '#markersBtn', 'cues.csv', b'\xff\xfe' + PREMIERE_MARKERS.encode('utf-16-le'))
    rev = pg.inner_text('#oftReviewList')
    check('00:11:02:00 to 00:12:30:00 becomes 00:11:05:00 to 00:12:40:00' in rev and 'River Song' in rev, 'cue markers match music in the clearance log by cue number')
    pg.click('#oftReviewApply'); pg.wait_for_timeout(200)
    data = saved_json(pg, fake)
    hymn = next(e for e in data['thirdPartyElements'] if e['id'] == 'sample-03')
    check(hymn['tcIn'] == '00:11:05:00' and hymn['tcOut'] == '00:12:40:00' and any(e.get('music', {}).get('title') == 'River Song' for e in data['thirdPartyElements']), 'applies the cue timings and adds music that isn\'t in the log')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()
    # Archive and music in a locked cut
    ctx, pg, errs = new_page(browser, 'clearance-log', fake)
    open_sample(pg, fake)
    pick_file(pg, '#edlBtn', 'lock.edl', LOCK_EDL.encode())
    rev = pg.inner_text('#oftReviewList'); intro = pg.inner_text('#oftReviewIntro')
    check('1 of them your own footage' in intro and 'newsreel_1966.mov' in rev and 'Flood of 1965' in rev and 'A001C001' not in rev, 'the edit list separates own footage, known elements and new material')
    pg.click('#oftReviewApply'); pg.wait_for_timeout(200)
    data = saved_json(pg, fake)
    el = next(e for e in data['thirdPartyElements'] if e['id'] == 'sample-01')
    new = next((e for e in data['thirdPartyElements'] if e.get('description') == 'newsreel_1966.mov'), None)
    check(el.get('uses') == [{'tcIn': '01:00:10:00', 'tcOut': '01:00:24:00', 'sourceIn': '00:12:30:00', 'sourceOut': '00:12:44:00'}] and el['tcIn'] == '01:00:10:00' and new and len(new['uses']) == 1, 'updates each element\'s uses from the edit and adds new material')
    pick_file(pg, '#edlBtn', 'lock2.edl', LOCK_EDL.split('002')[0].encode())
    check('Flood of 1965' in pg.inner_text('#oftReviewList') and 'Not in this file' in pg.inner_text('#oftReviewList'), 'shows elements that are no longer in the cut')
    pg.click('#oftReviewCancel')
    check(not errs, 'no page errors %s' % errs)
    ctx.close()

def test_template_columns(browser, fake):
    for name, template in TEMPLATE_EXPORTS:
        ctx, pg, errs = new_page(browser, name, fake)
        open_sample(pg, fake)
        with pg.expect_download() as d:
            pg.click('#csvBtn')
        exported = next(csv.reader(io.StringIO(open(d.value.path(), encoding='utf-8-sig').read())))
        wanted = next(csv.reader(io.StringIO((root / 'templates' / template).read_text(encoding='utf-8-sig'))))
        remaining = iter(exported)
        check(all(col in remaining for col in wanted), '%s: template columns appear in the export, in order' % template)
        check(not errs, 'no page errors %s' % errs)
        ctx.close()

def main():
    global FALLBACK
    mode = sys.argv[1] if len(sys.argv) > 1 else 'chromium'
    FALLBACK = mode == 'chromium-fallback'
    engine = 'chromium' if FALLBACK else mode
    fake = mode == 'chromium'
    with sync_playwright() as p:
        # PLAYWRIGHT_CHANNEL=chrome uses an installed Google Chrome instead of Playwright's own Chromium (CI does this).
        channel = os.environ.get('PLAYWRIGHT_CHANNEL') if engine == 'chromium' else None
        browser = getattr(p, engine).launch(headless=True, **({'channel': channel} if channel else {}))
        print('#### %s %s' % (mode, browser.version))
        for name in TOOLS:
            for label, fn in [('core', lambda: test_core(browser, name, fake)), ('phone', lambda: test_phone(browser, name, fake)),
                              ('dark mode', lambda: test_dark(browser, name, fake)), ('print', lambda: test_print(browser, name, fake, fake)),
                              ('skip and home links', lambda: test_skip_link(browser, name))]:
                print('== %s / %s' % (name, label))
                fn()
        print('== call-sheet / spreadsheet export')
        test_call_sheet_export(browser, fake)
        print('== release-tracker / releases, coverage and scans')
        test_release_tracker(browser, fake)
        print('== credits-builder / credits, requirements and export')
        test_credits_builder(browser, fake)
        print('== name-supers / flags, spelling and export')
        test_name_supers(browser, fake)
        print('== subject-tracker / filters, follow-ups and adding people')
        test_subject_tracker(browser, fake)
        test_vcard(browser, fake)
        print('== research-log / tabs, statuses and sending to the clearance log')
        test_research_log(browser, fake)
        print('== comps-tracker / sources, tags and the comps page')
        test_comps_tracker(browser, fake)
        print('== treatment-builder / counts, project lines and versions')
        test_treatment_builder(browser, fake)
        print('== pitch-deck / slides, images and print sizes')
        test_pitch_deck(browser, fake)
        print('== grant-calendar / deadlines, materials, calendar file and links')
        test_grant_calendar(browser, fake)
        print('== narrative-library / counts, versions, sets and who got what')
        test_narrative_library(browser, fake)
        print('== budget / lines, fringes, versions and the top sheet')
        test_budget(browser, fake)
        print('== budget-converter / mapping, formats and totals')
        test_budget_converter(browser, fake)
        print('== finance-plan / sources, grants, gap and timing')
        test_finance_plan(browser, fake)
        print('== funder-crm / steps, log, people and links')
        test_funder_crm(browser, fake)
        print('== cash-flow / schedule, income, balance and shortfalls')
        test_cash_flow(browser, fake)
        print('== shooting-calendar / days, trips, call sheets and exports')
        test_shooting_calendar(browser, fake)
        print('== interview-prep / beats, questions and the guide')
        test_interview_prep(browser, fake)
        print('== field-journal / entries, tags, search and Markdown')
        test_field_journal(browser, fake)
        print('== home page / tools, search and links')
        test_hub(browser, fake)
        test_versions(browser, fake)
        test_offline(browser, fake)
        test_new_project(browser, fake)
        test_project_setup(browser, fake)
        test_compare_versions(browser, fake)
        test_translations(browser, fake)
        print('== people')
        test_people(browser, fake)
        print('== location-scout / places')
        test_location_places(browser, fake)
        print('== location-scout / scouts, photos and releases')
        test_location_scout(browser, fake)
        print('== deal-memos / calendar, budget, signed copies and print')
        test_deal_memos(browser, fake)
        test_deal_memo_timecards(browser, fake)
        print('== gear-list / gear, packages, costs and print')
        test_gear_list(browser, fake)
        print('== coi-permit-tracker / certificates, permits and shoot-day checks')
        test_coi_permits(browser, fake)
        print('== travel-sheet / trips, travel for each person and print')
        test_travel_sheet(browser, fake)
        print('== risk-plan / hazards, check-ins and two prints')
        test_risk_plan(browser, fake)
        print('== security-checklist / items, people and high-risk shoots')
        test_security_checklist(browser, fake)
        print('== press-list / outlets, beats, screeners, RSVPs and coverage')
        test_press_list(browser, fake)
        print('== script-breakdown / a Fountain script, cast, sets, elements and a newer draft')
        test_script_breakdown(browser, fake)
        print('== stripboard / scenes onto shoot days, company moves and a new day')
        test_stripboard(browser, fake)
        print('== day-out-of-days / work, hold, travel, drop and pick up')
        test_day_out_of_days(browser, fake)
        print('== sides / a day\'s scenes from the script, and from the call sheet')
        test_sides(browser, fake)
        print('== shot-list / shots by scene, frames, storyboard and two prints')
        test_shot_list(browser, fake)
        print('== scene and take numbers / call sheet, camera reports and the daily report')
        test_scene_takes(browser, fake)
        print('== costs to the budget / gear, travel and permits, and where lines come from')
        test_budget_links(browser, fake)
        print('== spent and committed / cash flow and budget-to-actuals')
        test_spent_and_committed(browser, fake)
        print('== links between tools / releases, moments, QC and cuts, funders and the smaller links')
        test_shared_links(browser, fake)
        print('== partner-crm / partners, commitments and screenings')
        test_partner_crm(browser, fake)
        print('== screenings / edit and remove a screening in the press list and partner CRM')
        test_screening_edit(browser, fake)
        print('== discussion-guide / synopsis, questions, resources and print')
        test_discussion_guide(browser, fake)
        print('== archive-log / copies, manifests, read-back checks and export')
        test_archive_log(browser, fake)
        print('== camera-sound-reports / cards, clips, call sheets and CSV')
        test_camera_sound(browser, fake)
        print('== interview-log / moments, releases and the paper edit')
        test_interview_log(browser, fake)
        print('== daily-production-report / hours, call sheet start, incidents and CSV')
        test_daily_report(browser, fake)
        print('== expense-log / totals, receipts, per diems and CSV')
        test_expense_log(browser, fake)
        test_expense_statements(browser, fake)
        print('== festival-submissions / ordering, flags, screenings and CSV')
        test_festivals(browser, fake)
        print('== footage-log / imports, tags, filters and CSV')
        test_footage_log(browser, fake)
        print('== paper-edit / transcripts, bites, scenes and the edit list')
        test_paper_edit(browser, fake)
        test_edit_exports(browser, fake)
        test_cue_sheet_series(browser, fake)
        test_office_exports(browser, fake)
        test_titling_exports(browser, fake)
        print('== structure-board / cards, drag, threads and print')
        test_structure_board(browser, fake)
        print('== cut-tracker / notes, carrying and the locked cut')
        test_cut_tracker(browser, fake)
        print('== budget-to-actuals / lines, estimates and the cost report')
        test_budget_actuals(browser, fake)
        print('== fair-use-log / factors, countries and the memo')
        test_fair_use(browser, fake)
        print('== license-tracker / terms, payments and options')
        test_license_tracker(browser, fake)
        print('== clearance-report / scripts, marks and clearances')
        test_clearance_report(browser, fake)
        print('== chain-of-title / checklist, links and the binder')
        test_chain_of_title(browser, fake)
        print('== festival-strategy / premiere clashes, fees and the run')
        test_festival_strategy(browser, fake)
        print('== press-notes / sections, bios, stills and print')
        test_press_notes(browser, fake)
        print('== stills-library / captions, releases, approvals and the caption sheet')
        test_stills_library(browser, fake)
        print('== awards-social / awards, posts, suggestions and the calendar file')
        test_awards_social(browser, fake)
        test_month_views(browser, fake)
        test_charts(browser, fake)
        test_small_screen_fixes(browser, fake)
        test_cant_run_and_side_panel(browser, fake)
        print('== rights-matrix / the grid, overlaps and reverting rights')
        test_rights_matrix(browser, fake)
        print('== deliverables / the list, the project and the checklist')
        test_deliverables(browser, fake)
        print('== qc-tracker / reports, issues, versions and the fix list')
        test_qc_tracker(browser, fake)
        print('== waterfall / tiers, scenarios, break-even and actual revenue')
        test_waterfall(browser, fake)
        print('== revenue-tracker / statements, totals and payments')
        test_revenue_tracker(browser, fake)
        print('== bookings / terms, payments, materials and totals')
        test_bookings(browser, fake)
        print('== theory-of-change / outcomes, indicators, gaps and the diagram')
        test_theory_of_change(browser, fake)
        print('== campaign-links / tagging, bulk, QR codes, the naming rule and print')
        test_campaign_links(browser, fake)
        test_campaign_links_fixes(browser, fake)
        print('== screening-kit / sections, images, checklist and print')
        test_screening_kit(browser, fake)
        print('== impact-report / results, attendance, stories and print')
        test_impact_report(browser, fake)
        print('== final-cost-report / layouts, variance notes and export')
        test_final_cost_report(browser, fake)
        print('== grant-reports / reports for awarded grants, narratives, costs and impact')
        test_grant_reports(browser, fake)
        print('== contract-archive / index, signed copies and the folder layout')
        test_contract_archive(browser, fake)
        print('== every tool / saving without changes keeps the project as it was')
        test_roundtrip(browser, fake)
        print('== shared file / merging, names, who has it open and conflicted copies')
        test_shared_file(browser, fake)
        print('== shared file / remembering the open file across tools')
        test_remember_file(browser, fake)
        print('== home page / project dashboard, calendar file and summaries')
        test_dashboard(browser, fake)
        test_project_page(browser, fake)
        test_carry_project(browser, fake)
        test_browser_note(browser, fake)
        print('== shared code / the calendar file in a tool with dates')
        test_tool_calendar(browser, fake)
        print('== every tool with a template / importing from a spreadsheet')
        test_imports(browser, fake)
        test_service_imports(browser, fake)
        print('== money / currencies, fringes with caps and several rates in a deal memo')
        test_money(browser, fake)
        print('== waterfall / pari passu, corridors and interest')
        test_waterfall_terms(browser, fake)
        test_waterfall_pools(browser, fake)
        print('== edit imports / transcripts, markers and edit lists')
        test_edit_imports(browser, fake)
        print('== templates / columns match the tools\' exports')
        test_template_columns(browser, fake)
        browser.close()
    print('FAILS', fails)
    sys.exit(1 if fails else 0)

main()
