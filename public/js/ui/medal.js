const iconPaths = {
  calendar: ["M7 3v3", "M17 3v3", "M4 9h16", "M5 5h14v15H5z"],
  crown: ["m3 8 4 4 5-7 5 7 4-4-2 12H5L3 8Z"],
  disc: ["M12 12m-8 0a8 8 0 1 0 16 0a8 8 0 1 0-16 0", "M12 12m-2 0a2 2 0 1 0 4 0a2 2 0 1 0-4 0"],
  flame: ["M12 22a7 7 0 0 0 7-7c0-4-3-6-4-10-2 2-2 4-2 4-1-3-3-5-5-7 0 5-4 8-4 13a8 8 0 0 0 8 7Z"],
  link: ["M10 13a5 5 0 0 0 7.1 0l3-3A5 5 0 0 0 13 2.9l-1.7 1.7", "M14 11a5 5 0 0 0-7.1 0l-3 3A5 5 0 0 0 11 21.1l1.7-1.7"],
  note: ["M9 18V5l12-2v13", "M9 18a3 3 0 1 1-6 0a3 3 0 1 1 6 0Z", "M21 16a3 3 0 1 1-6 0a3 3 0 1 1 6 0Z"],
  pulse: ["M3 12h4l3-7 4 14 3-7h4"],
  repeat: ["M17 2l4 4-4 4", "M3 11V9a3 3 0 0 1 3-3h15", "M7 22l-4-4 4-4", "M21 13v2a3 3 0 0 1-3 3H3"],
  rocket: ["M5 19c-1.5 0-2.5 1-2.5 2.5C4 21.5 5 20.5 5 19Z", "M12 15l-3 3-3-3 3-3", "M9 12l3-3c2-2 5-3 9-3 0 4-1 7-3 9l-3 3-6-6Z", "M15 9h.01"],
  shield: ["M12 22s8-4 8-11V5l-8-3-8 3v6c0 7 8 11 8 11Z", "m9 12 2 2 4-4"],
  star: ["m12 3 2.7 5.5 6.1.9-4.4 4.3 1 6.1-5.4-2.9-5.4 2.9 1-6.1-4.4-4.3 6.1-.9L12 3Z"],
  trophy: ["M8 21h8", "M12 17v4", "M7 4h10v5a5 5 0 0 1-10 0V4Z", "M7 6H4v2a4 4 0 0 0 4 4", "M17 6h3v2a4 4 0 0 1-4 4"]
};

export function createMedal(doc, {
  icon = "star",
  tier = 0,
  label = "Medalla bloqueada",
  size = "card"
} = {}) {
  const medal = doc.createElement("span");
  medal.className = `achievement-medal achievement-medal--${size}`;
  medal.dataset.tier = tier > 0 ? String(tier) : "locked";
  medal.setAttribute("role", "img");
  medal.setAttribute("aria-label", label);

  const svg = doc.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("fill", "none");
  svg.setAttribute("stroke", "currentColor");
  svg.setAttribute("stroke-width", "1.8");
  svg.setAttribute("stroke-linecap", "round");
  svg.setAttribute("stroke-linejoin", "round");
  svg.setAttribute("aria-hidden", "true");
  for (const pathData of iconPaths[icon] || iconPaths.star) {
    const path = doc.createElementNS("http://www.w3.org/2000/svg", "path");
    path.setAttribute("d", pathData);
    svg.append(path);
  }
  medal.append(svg);
  return medal;
}
