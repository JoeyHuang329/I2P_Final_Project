(() => {
  const el = id => document.getElementById(id);
  const arena = el("arena"), zh = arena.dataset.zh === "1";
  let last = Number(arena.dataset.events), beaten = Number(arena.dataset.defeated);
  let hold = 0;                                              // keep "defeated" on screen until then
  window.updateBattle = fight => {
    if (fight.events < last) return;
    el("boss-hp").textContent = fight.hp;
    el("boss-max").textContent = fight.max_hp;
    el("boss-level").textContent = fight.level;
    el("boss-bar").max = fight.max_hp;                       // before value, which is clamped to max
    el("boss-bar").value = fight.hp;
    el("boss-chain").textContent = "×" + fight.combo;
    el("boss-best").textContent = fight.best;
    if (fight.defeated.length > beaten) {
      beaten = fight.defeated.length;
      hold = Date.now() + 1500;
      arena.dataset.won = "1";
      el("boss-effect").textContent = arena.dataset.next
        .replace("{a}", fight.defeated[beaten - 1]).replace("{b}", fight.level);
      setTimeout(() => { if (Date.now() >= hold - 20) arena.dataset.won = "0"; }, 1500);
    } else if (fight.events && Date.now() >= hold) {
      el("boss-effect").textContent = fight.damage
        ? (zh ? "命中 " : "Hit  ") + "−" + fight.damage + " HP"
        : (zh ? "連擊中斷 · 0 傷害" : "Combo reset · 0 damage");
    }
    if (fight.events > last && fight.damage) {
      arena.classList.remove("struck");
      void arena.offsetWidth;
      arena.classList.add("struck");
    }
    last = fight.events;
  };
})();
