/**
 * Generates a crisp 1080x1920 shareable Garmin Wrapped PNG poster via Canvas API.
 */
window.downloadWrappedCard = function downloadWrappedCard(report) {
  const finale = (report.slides || []).find((s) => s.id === "finale");
  if (!finale) return;

  const W = 1080;
  const H = 1920;
  const canvas = document.createElement("canvas");
  canvas.width = W;
  canvas.height = H;
  const ctx = canvas.getContext("2d");

  // Bright Garmin-inspired vertical gradient background
  const bg = ctx.createLinearGradient(0, 0, W, H);
  bg.addColorStop(0, "#004E89");
  bg.addColorStop(0.48, "#007CC3");
  bg.addColorStop(1, "#00C896");
  ctx.fillStyle = bg;
  ctx.fillRect(0, 0, W, H);

  // Decorative contour curves
  ctx.strokeStyle = "rgba(255, 255, 255, 0.14)";
  ctx.lineWidth = 4;
  for (let i = 0; i < 4; i++) {
    ctx.beginPath();
    const yBase = 1280 + i * 110;
    ctx.moveTo(-40, yBase);
    ctx.bezierCurveTo(280, yBase - 140, 680, yBase + 130, W + 40, yBase - 90);
    ctx.stroke();
  }

  // Top Garmin Delta Badge
  ctx.fillStyle = "rgba(255,255,255,0.18)";
  roundRect(ctx, 84, 96, 440, 74, 37);
  ctx.fill();
  ctx.fillStyle = "#FFFFFF";
  ctx.font = "800 30px 'Outfit', sans-serif";
  ctx.fillText(`▲  GARMIN WRAPPED • ${report.year}`, 118, 144);

  // Athlete Name & Archetype
  ctx.fillStyle = "rgba(255,255,255,0.88)";
  ctx.font = "700 34px 'Plus Jakarta Sans', sans-serif";
  ctx.fillText((finale.athlete_name || "Garmin Athlete").toUpperCase(), 84, 270);

  const arch = finale.archetype || { emoji: "🔥", title: "All-Season Explorer", tagline: "" };
  ctx.fillStyle = "#FFFFFF";
  ctx.font = "900 84px 'Outfit', sans-serif";
  ctx.fillText(`${arch.emoji} ${arch.title}`, 84, 376);

  ctx.fillStyle = "rgba(255,255,255,0.92)";
  ctx.font = "500 34px 'Plus Jakarta Sans', sans-serif";
  wrapText(ctx, arch.tagline || "A full year of showing up.", 84, 446, W - 168, 48);

  // Stat Tiles Grid
  const stats = finale.headline_stats || [];
  const startY = 610;
  const tileW = 434;
  const tileH = 216;
  const gap = 44;

  stats.slice(0, 4).forEach((st, idx) => {
    const col = idx % 2;
    const row = Math.floor(idx / 2);
    const x = 84 + col * (tileW + gap);
    const y = startY + row * (tileH + gap);

    ctx.fillStyle = "rgba(255,255,255,0.16)";
    roundRect(ctx, x, y, tileW, tileH, 34);
    ctx.fill();
    ctx.strokeStyle = "rgba(255,255,255,0.28)";
    ctx.lineWidth = 2;
    ctx.stroke();

    ctx.fillStyle = "rgba(255,255,255,0.82)";
    ctx.font = "700 28px 'Plus Jakarta Sans', sans-serif";
    ctx.fillText(st.label.toUpperCase(), x + 34, y + 66);

    ctx.fillStyle = "#FFFFFF";
    ctx.font = "900 66px 'Outfit', sans-serif";
    const displayVal = typeof window.convertGarminUnitText === "function"
      ? window.convertGarminUnitText(st.value)
      : st.value;
    ctx.fillText(displayVal, x + 34, y + 154);
  });

  // Top Sport Wide Banner
  const topSport = stats[4];
  if (topSport) {
    const y = startY + 2 * (tileH + gap);
    ctx.fillStyle = "rgba(255,255,255,0.20)";
    roundRect(ctx, 84, y, W - 168, 176, 34);
    ctx.fill();

    ctx.fillStyle = "rgba(255,255,255,0.85)";
    ctx.font = "700 26px 'Plus Jakarta Sans', sans-serif";
    ctx.fillText("TOP SPORT OF THE YEAR", 122, y + 60);

    ctx.fillStyle = "#FFFFFF";
    ctx.font = "900 56px 'Outfit', sans-serif";
    ctx.fillText(topSport.value, 122, y + 132);
  }

  // Bonus streak / steps callout
  const bonusY = 1360;
  ctx.fillStyle = "#FFD166";
  ctx.font = "800 38px 'Outfit', sans-serif";
  const streakLine = `🔥 Longest Active Streak: ${finale.longest_streak || 0} days`;
  ctx.fillText(streakLine, 84, bonusY);
  if (finale.total_steps) {
    ctx.fillStyle = "#FFFFFF";
    ctx.font = "700 34px 'Plus Jakarta Sans', sans-serif";
    ctx.fillText(`👟 ${Number(finale.total_steps).toLocaleString()} total steps logged`, 84, bonusY + 62);
  }

  // Footer
  ctx.fillStyle = "rgba(255,255,255,0.82)";
  ctx.font = "700 28px 'Plus Jakarta Sans', sans-serif";
  ctx.fillText("Created with Garmin Wrapped", 84, H - 100);

  const filename = `garmin-wrapped-${report.year || "year"}.png`;

  // On iOS/mobile browsers that support Web Share Level 2 with files, open native share sheet
  // so users can save directly to Photos or share to Stories/Messages; fallback to download.
  const triggerFallbackDownload = () => {
    const link = document.createElement("a");
    link.download = filename;
    link.href = canvas.toDataURL("image/png");
    link.click();
  };

  if (typeof canvas.toBlob === "function" && navigator.canShare && navigator.share) {
    canvas.toBlob(async (blob) => {
      if (!blob) {
        triggerFallbackDownload();
        return;
      }
      const file = new File([blob], filename, { type: "image/png" });
      if (navigator.canShare({ files: [file] })) {
        try {
          await navigator.share({
            files: [file],
            title: `${report.athlete_name || "My"} Garmin Wrapped ${report.year || ""}`.trim(),
          });
          return;
        } catch (err) {
          if (err && err.name === "AbortError") return;
        }
      }
      triggerFallbackDownload();
    }, "image/png");
    return;
  }

  triggerFallbackDownload();
};

function roundRect(ctx, x, y, w, h, r) {
  ctx.beginPath();
  ctx.moveTo(x + r, y);
  ctx.arcTo(x + w, y, x + w, y + h, r);
  ctx.arcTo(x + w, y + h, x, y + h, r);
  ctx.arcTo(x, y + h, x, y, r);
  ctx.arcTo(x, y, x + w, y, r);
  ctx.closePath();
}

function wrapText(ctx, text, x, y, maxWidth, lineHeight) {
  const words = text.split(" ");
  let line = "";
  for (let i = 0; i < words.length; i++) {
    const test = line + words[i] + " ";
    if (ctx.measureText(test).width > maxWidth && i > 0) {
      ctx.fillText(line.trim(), x, y);
      line = words[i] + " ";
      y += lineHeight;
    } else {
      line = test;
    }
  }
  ctx.fillText(line.trim(), x, y);
}
