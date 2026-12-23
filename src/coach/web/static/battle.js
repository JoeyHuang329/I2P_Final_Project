(() => {
  const el = id => document.getElementById(id);
  const arena = el("arena"), zh = arena.dataset.zh === "1";
  let last = Number(arena.dataset.events);
  window.updateBattle = fight => {
    if (fight.events < last) return;
    el("boss-hp").textContent = fight.hp;
    el("boss-bar").value = fight.hp;
    el("boss-chain").textContent = "×" + fight.combo;
    el("boss-best").textContent = fight.best;
    const won = fight.hp === 0;
    arena.dataset.won = won ? "1" : "0";
    if (won) {
      el("boss-effect").textContent = zh ? "勝利！結束訓練可查看分析" : "Victory! End the set for your review.";
    } else if (fight.events) {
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
