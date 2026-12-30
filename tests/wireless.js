// Run with node and jsdom against a patched LuCI tree.
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const { JSDOM } = require('jsdom');
const { document } = new JSDOM().window;
function E(tag, attrs = {}, children = []) {
    if (typeof attrs === 'string') [children, attrs] = [attrs, {}];
    const el = document.createElement(tag);
    for (const [name, value] of Object.entries(attrs))
        if (value == null) continue;
        else if (typeof value === 'function') el.addEventListener(name, value);
        else el.setAttribute(name, value);
    el.append(...[children].flat());
    return el;
}
String.prototype.format = function(...args) { return this.replace(/%[dhs]/g, () => args.shift()); };
const freqs = [{ band: 2, channel: 1 }, { band: 5, channel: 36, mhz: 5180 }, { band: 6, channel: 37 }];
async function page(configs, frequencies = freqs, info = null) {
    const devices = configs.map((cfg, i) => ({ getName: () => `radio${i}`, get: k => cfg[k], isDisabled: () => cfg.disabled === '1', getScanList: cfg.scan }));
    const env = {
        view: { extend: v => v }, rpc: { declare: ({ method, reject, nobatch }) => async name => {
            if (method === 'scan') {
                assert(reject && nobatch);
                return devices.find(d => d.getName() === name).getScanList();
            }
            if (method === 'info') return info ?? { bssid: '00:11:22:33:44:55', channel: 36, center_chan1: 36 };
            return frequencies;
        } },
        network: { getWifiDevices: async () => devices },
        ui: { createHandlerFn: (v, k) => v[k].bind(v), tabs: { initTabGroup() {} } }, poll: { add() {} },
        L: { bind: (fn, self, ...args) => fn.bind(self, ...args), resource: s => s },
        document, E, _: s => s, random: { derive_color: () => '#123456' },
        cbi_update_table(table, rows, placeholder) {
            table.entries = rows;
            table.width = rows[0]?.[3]?.textContent;
            table.textContent = rows.length || placeholder || 'empty';
        },
        ResizeObserver: class {
            constructor(callback) { this.callback = callback; }
            observe(el) { el.resize = () => this.callback([{ target: el }]); }
        },
        requestAnimationFrame() {}
    };
    const view = Function(...Object.keys(env), fs.readFileSync(`${process.argv[2]}/modules/luci-mod-status/htdocs/luci-static/resources/view/status/channel_analysis.js`, 'utf8'))(...Object.values(env));
    view.loadSVG = async () => E('div', {}, E('svg'));
    const dom = view.render(await view.load());
    return { dom, view };
}
async function hiddenScan() {
    const scan = async () => [{band:5, channel:36, bssid:'11:22:33:44:55:66', signal:-50}];
    const { view } = await page([{band:'5g', radio:'0', scan}]);
    view.active_tab = 'radio05';
    const el = view.radios.radio05.graph.graph;
    let visible = true;
    Object.defineProperty(el, 'offsetWidth', {get: () => visible ? 642 : 0});
    Object.defineProperty(el, 'offsetHeight', {get: () => visible ? 400 : 0});
    const pending = view.handleScanRefresh();
    visible = false;
    await pending;
    visible = true;
    view.radios.radio05.layout();
    assert.match(el.querySelector('g polyline').getAttribute('points'), /,398$/);
}
async function geometry() {
    const f = [36,40,44,48,52,56,60,64,100,104,108,112].map(channel => ({band:5, channel, mhz:5000+5*channel}));
    const op = {channel_width:80, center_freq_1:42};
    const scan = async () => [{bssid:'11:22:33:44:55:66', channel:36, band:5, signal:-50, vht_operation:op}];
    const { view } = await page([{band:'5g', radio:'0', scan}], f);
    view.active_tab = 'radio05';
    const { graph, table } = view.radios.radio05;
    Object.defineProperty(graph.graph, 'offsetWidth', {value:642});
    const lines = async second => {
        op.center_freq_2 = second;
        await view.handleScanRefresh();
        return Array.from(graph.graph.querySelectorAll('g polyline[style*="stroke"]'), n => n.getAttribute('points'));
    };
    const first = await lines(0);
    assert.equal(first.length, 1);
    const split = await lines(106);
    assert.equal(table.width, '80+80 MHz');
    assert.equal(split.length, 2);
    assert.equal(split[0], first[0]);
    assert.notEqual(split[0], split[1]);
    assert.equal((await lines(50)).length, 1);
    assert.equal(table.width, '160 MHz');
    assert.deepEqual(await lines(106), split);
    console.log('OK: separate and contiguous centers');
}
async function expiry() {
    const ap = {band:5, channel:36, bssid:'11:22:33:44:55:66', signal:-47};
    let visible = true;
    const { view } = await page([{band:'5g', scan:async () => visible ? [{...ap}] : []}]);
    view.active_tab = 'radio05';
    const radio = view.radios.radio05;
    const refresh = async (present, count) => {
        visible = present;
        await view.handleScanRefresh();
        assert.equal(radio.table.entries.length, count);
        assert.equal(Object.keys(radio.scanCache).length, count);
        assert.equal(radio.graph.graph.querySelectorAll('g').length, count);
        if (count) {
            const badge = radio.table.entries[0][0];
            assert.equal(badge.querySelector('[data-signal]').dataset.signal, '-47');
            assert.equal(badge.style.opacity, present ? '' : '0.5');
            assert.equal(radio.graph.graph.querySelector('g').style.opacity, badge.style.opacity);
        }
    };
    await refresh(true, 1);
    await refresh(false, 1);
    await refresh(true, 1);
    await refresh(false, 1);
    await refresh(false, 0);
    await refresh(false, 0);
    await refresh(true, 1);
    console.log('OK: one missed scan, expiry and reappearance');
}
async function localMarker() {
    const info = {bssid:'00:11:22:33:44:55', channel:36, frequency:5180, center_chan1:36, htmode:'HE20'};
    const { view } = await page([{band:'5g', scan:async () => []}], freqs, info);
    view.active_tab = 'radio05';
    const radio = view.radios.radio05;
    for (const signal of [-53, -71, undefined]) {
        info.signal = signal;
        await view.handleScanRefresh();
        assert.equal(radio.table.entries.length, 1);
        assert.equal(radio.table.entries[0][0], '—');
        assert.equal(info.signal, signal);
        assert.equal(radio.graph.graph.querySelector('g text').getAttribute('y'), '38');
    }
    console.log('OK: local marker does not report RSSI');
}
async function resize() {
    let scans = 0, width = 642;
    const { view } = await page([{scan:async () => {
        scans++;
        return [{band:5,channel:36,bssid:'11:22:33:44:55:66',signal:-50}];
    }}]);
    view.active_tab = 'radio05';
    const { graph, table } = view.radios.radio05;
    const el = graph.graph;
    Object.defineProperty(el, 'offsetWidth', {get: () => width});
    await view.handleScanRefresh();
    const points = () => el.querySelector('g polyline').getAttribute('points');
    const wide = points(), grid = el.querySelectorAll('line').length;
    width = 0;
    el.resize?.();
    assert.equal(points(), wide);
    width = 322;
    el.resize?.();
    assert.notEqual(points(), wide);
    assert.equal(graph.offset_tbl[36], 160);
    width = 642;
    el.resize?.();
    assert.equal(points(), wide);
    assert.equal(el.querySelectorAll('line').length, grid);
    assert.equal(el.querySelectorAll('g polyline').length, 1);
    assert.equal(table.entries.length, 1);
    assert.equal(scans, 1);
    console.log('OK: resize reuses scan results');
}
async function retry() {
    let fail = false, count = 0;
    const { view } = await page([{band:'5g', scan:async () => {
        count++;
        if (fail) throw new Error('timeout');
        return [{band:5,channel:36,bssid:'11:22:33:44:55:66',signal:-50}];
    }}]);
    view.active_tab = 'radio05';
    const radio = view.radios.radio05;
    await view.handleScanRefresh();
    assert(radio.graph.graph.querySelector('g'));
    fail = true;
    await view.handleScanRefresh();
    assert.equal(radio.table.textContent, 'Error');
    assert.equal(radio.graph.graph.querySelector('g'), null);
    assert.equal(radio.loadedOnce, false);
    fail = false;
    radio.table.parentNode.dataset.tabActive = 'true';
    radio.table.parentNode.dispatchEvent(new document.defaultView.CustomEvent('cbi-tab-active', {detail:{tab:view.active_tab}}));
    await radio.pending;
    assert.equal(count, 3);
    assert(radio.loadedOnce);
    console.log('OK: failed refresh and reactivation');
}
async function indoor() {
    const code = fs.readFileSync(`${process.argv[2]}/modules/luci-mod-network/htdocs/luci-static/resources/view/network/wireless.js`, 'utf8');
    const methods = code.slice(code.indexOf('setValues: function(sel'), code.indexOf('setInitialValues: function('));
    const field = Function('E', `return ({${methods}})`)(E);
    field.map = {checkDepends() {}};
    field.channels = {'5g':[36,'36',{available:false},40,'40',{available:true,no_outdoor:true},44,'44',{available:true}]};
    const band = E('select', {class:'band'}, E('option',{value:'5g'}));
    const channel = E('select', {class:'channel'});
    const warning = E('div', {class:'restricted_channel'});
    const elem = E('div', {}, [band,E('label', {}, channel),warning]);
    field.toggleWifiChannel(elem);
    assert.equal(channel.value, '40');
    assert.equal(warning.style.display, '');
    channel.value = '44';
    field.toggleWifiChannel(elem);
    assert.equal(warning.style.display, 'none');
    console.log('OK: indoor restriction after filtered channel');
}
for (const test of [hiddenScan, geometry, resize, retry, expiry, localMarker, indoor])
    test().catch(e => { console.error(e); process.exitCode = 1; });
