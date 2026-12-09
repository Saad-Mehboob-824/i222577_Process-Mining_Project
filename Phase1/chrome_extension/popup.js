(async () => {
  const state = document.getElementById("state");
  const details = document.getElementById("details");
  try {
    const s = await (await fetch("http://127.0.0.1:8765/status")).json();
    state.innerHTML = s.paused
      ? '<span class="dot warn"></span>Connected, paused'
      : '<span class="dot ok"></span>Connected, recording';
    details.innerHTML =
      `<div class="row"><span>Events this session</span><b>${s.events_written}</b></div>` +
      `<div class="row"><span>Session</span><span>${s.session_id}</span></div>`;
  } catch {
    state.innerHTML = '<span class="dot off"></span>Logger not running';
    details.textContent = "Events are held in memory and sent once the logger starts.";
  }
})();
