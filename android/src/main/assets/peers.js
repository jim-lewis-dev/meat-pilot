"use strict";
(() => {
  const pending = new Map();
  let sequence = 0;
  let panel = null, timer, status, pairing, available, busy, message, address;
  let confirmKey = "";
  function call(action, payload = {}) {
    const id = String(++sequence);
    return new Promise((resolve, reject) => {
      pending.set(id, {resolve, reject});
      try { window.MeatPilot.peer(id, action, JSON.stringify(payload)); }
      catch (error) { pending.delete(id); reject(error); }
    });
  }
  function receive(id, data, error) {
    const waiter = pending.get(id);
    if (!waiter) return;
    pending.delete(id);
    if (error) waiter.reject(new Error(error)); else waiter.resolve(data);
  }
  function closed() {
    clearTimeout(timer);
    const closePair = pairing || busy === "pair_open";
    panel = null; pairing = null;
    if (closePair) call("pair_close").catch(() => {});
  }
  function open() {
    const {el, openSheet} = window.MP;
    const fresh = el("section", {id:"peer-panel"});
    openSheet("Device sync", fresh);
    panel = fresh; status = null; pairing = null; available = null; busy = ""; message = ""; address = ""; confirmKey = "";
    run("status");
  }
  function schedule() {
    clearTimeout(timer);
    if (!panel || busy) return;
    timer = setTimeout(() => run(pairing?.open ? "pair_poll" : "status", {}, true), pairing?.open ? 1200 : 6000);
  }
  const notices = {share:"Workbook shared with your paired devices.", join:"Opened the shared workbook on this phone.",
    open:"Opened the phone workbook.",open_copy:"Opened the phone workbook.",forget:"Device forgotten.",unshare:"Sharing stopped. This phone still has its workbook.",
    resolve:"Saved your conflict choice.",disable:"Device sync is off."};
  async function run(action, args = {}, quiet = false) {
    if (!panel || busy) return;
    const here = panel;
    clearTimeout(timer);
    busy = action;
    confirmKey = "";
    if (!quiet) { message = ""; paint(); }
    try {
      const result = await call(action, args);
      if (here !== panel) return;
      if (action.startsWith("pair_")) {
        pairing = result?.open ? result : null;
        if (result?.message) message = result.message;
        if (result?.paired?.length) {
          message = "Device paired. You can now join a shared workbook.";
          pairing = null;
          await call("pair_close");
        }
      } else if (action === "available") available = result;
      else if (action === "status" || action === "enable" || action === "disable") status = result;
      else {
        if (action === "join" || action === "share" || action === "forget") available = null;
        message = notices[action] || "";
        if (["sync","resolve","join","open","open_copy","share"].includes(action)) window.MP.refresh();
      }
      if (action === "sync" && !message) message = Object.keys(result?.peer_errors || {}).length ? "A device could not be reached. This phone keeps its edits." : "Sync check complete.";
      if (action !== "status" && action !== "enable" && action !== "disable" && !(action === "pair_poll" && pairing)) {
        const next = await call("status");
        if (here !== panel) return;
        status = next;
      }
    } catch (error) {
      if (here !== panel) return;
      message = error.message || String(error);
      if (action === "pair_open" || action === "pair_close") pairing = null;
    } finally {
      if (here === panel) { busy = ""; paint(); schedule(); }
    }
  }
  function paint() {
    if (!panel) return;
    const {el, button} = window.MP;
    const savedFocus = panel.contains(document.activeElement) ? document.activeElement.id : null;
    const block = (title, ...nodes) => el("section", {class:"peer-block"}, el("h3",{},title), ...nodes);
    const small = text => el("p",{class:"muted"},text);
    const action = (label, verb, args={}, css="") => button(label, () => run(verb,args), css, {disabled:!!busy});
    const confirm = (label, verb, args, key) => button(confirmKey === key ? "Confirm "+label.toLowerCase() : label,
      () => { if (confirmKey === key) run(verb,args); else {confirmKey = key; paint();} }, "quiet", {disabled:!!busy});
    const row = (...items) => el("div",{class:"actions"},...items);
    const line = (title, ...items) => el("div",{class:"peer-line"},el("strong",{},title), ...items);
    const nodes = [];
    if (message) nodes.push(el("p",{class:"peer-message",role:"status"},message));
    if (!status && busy) nodes.push(small("Connecting to the phone’s sync service…"));
    if (!status && !busy) nodes.push(action("Retry","status"));
    if (status) {
      const active = Boolean(status.running);
      const addresses = (status.addresses||[]).join(" · ");
      nodes.push(block(status.name || "This phone",
        small(active ? (addresses || "Waiting for a local network.") : "Pair this phone with a computer to share fitness results over Wi-Fi."),
        ...(active ? [] : [action(status.enabled ? (status.allowed ? "Retry device sync" : "Allow local network") : "Turn on device sync", "enable",{},"primary")])));
      if (status.error) nodes.push(small(status.error));
      if (active) {
        const current = status.current;
        const currentNodes = [line(current?.name || window.MP.state?.file_name || "Current workbook")];
        if (current) {
          const syncTime = current.last_sync ? new Date(current.last_sync) : null;
          const formatted = syncTime && Number.isFinite(syncTime.getTime()) ? syncTime.toLocaleString(undefined,
            {dateStyle:"medium",timeStyle:"short"}) : current.last_sync;
          currentNodes.push(small(formatted ? "Last sync · "+formatted : "Waiting for the first sync."));
          if (Number.isFinite(current.pending)) currentNodes.push(small(current.pending+" pending change"+(current.pending===1?"":"s")));
          else currentNodes.push(small("Pending changes appear after another device joins."));
          currentNodes.push(row(action("Sync now","sync",{},"primary"),confirm("Stop sharing","unshare",{id:current.id},"unshare")));
          for (const conflict of current.conflicts || []) {
            const choices = conflict.candidates.map(c => {
              const val = c.value;
              const display = val === null ? "Deleted" : typeof val !== "object" ? String(val) :
                Object.entries(val).filter(([,v]) => v !== null && v !== "").map(([k,v]) => k+" "+(typeof v === "object" ? JSON.stringify(v) : v)).join(" · ");
              return el("div",{class:"peer-choice"},small(c.device || "Device"),el("p",{},display),
                action("Use this version","resolve",{id:current.id,conflict_id:conflict.id,choice:c.id}));
            });
            currentNodes.push(block("Choose a version · "+conflict.label,...choices));
          }
        } else {
          if (status.external) currentNodes.push(small("Sharing creates a phone copy of this ODS and opens it for logging. The document you selected stays as a snapshot."));
          else currentNodes.push(small("Share this workbook with devices you have paired."));
          currentNodes.push(action(status.external ? "Share a phone copy" :"Share this workbook","share",{},"primary"));
        }
        nodes.push(block("Current workbook",...currentNodes));
        const devices = [];
        for (const device of status.peers || []) {
          devices.push(line(device.name, small(status.peer_errors?.[device.peer_id] || device.address || ""),
            confirm("Forget device","forget",{peer_id:device.peer_id},device.peer_id)));
        }
        if (!pairing) devices.push(action("Pair a device","pair_open"));
        else {
          const req = pairing.request;
          if (req) {
            devices.push(line(req.name, small("Compare this number on both devices."),
              el("strong",{class:"peer-code"},String(req.number || "Waiting…"))));
            if (req.direction === "incoming" && !req.approved && req.number) {
              devices.push(action("Numbers match · Pair","pair_approve",{request_id:req.id},"primary"));
            } else devices.push(small("Waiting for approval on the other device."));
            devices.push(action("Cancel request","pair_cancel",{request_id:req.id}));
          } else {
            devices.push(small("Open pairing on the other device. Choose its name or enter its local address."));
            for (const dev of pairing.devices || []) devices.push(action(dev.name+" · "+dev.address,"pair_request",{peer_id:dev.peer_id}));
            const ip = el("input",{id:"peer-address",value:address,placeholder:"192.168.1.10:47631",
              autocapitalize:"off",autocorrect:"off",spellcheck:false,onInput:e=>{address=e.target.value;}});
            devices.push(el("label",{class:"field"},"Other device address",ip),
              button("Find by address",()=>{if(address.trim())run("pair_lookup",{address:address.trim()});},"",{disabled:!!busy}));
          }
          devices.push(action("Close pairing","pair_close"));
        }
        nodes.push(block("Paired devices",...devices));
        const remote = [action("Find shared workbooks","available")];
        if (available) {
          const joined = new Set((status.workbooks || []).map(w=>w.id));
          if (!available.length) remote.push(small("No shared workbooks found. Open Meat Pilot on a paired device and share its workbook."));
          for (const book of available) remote.push(line(book.name,small(book.peer_name || ""),
            joined.has(book.id) ? small("Already on this phone") : action("Join workbook","join",{id:book.id,peer_id:book.peer_id})));
        }
        nodes.push(block("On your other devices",...remote));
      }
      if (status.enabled) nodes.push(confirm("Turn off device sync","disable",{},"disable"));
      const copies = status.copies || [];
      if (copies.length) nodes.push(block("Phone copies",...copies.map(b=>line(b.name,
        b.current ? small("Open now") : action("Open copy","open_copy",{key:b.key})))));
    }
    if (busy && !["status","pair_poll"].includes(busy)) nodes.push(small("Working…"));
    panel.replaceChildren(...nodes);
    if (savedFocus === "peer-address") {
      const input = document.getElementById(savedFocus);
      if (input) {input.focus({preventScroll:true});input.setSelectionRange(input.value.length,input.value.length);}
    }
  }
  window.MPPeer = {open, closed, call, receive};
})();
