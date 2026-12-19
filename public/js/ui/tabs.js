export function attachRovingTabNavigation(tablist, activate) {
  const buttons = [...tablist.querySelectorAll('[role="tab"]')];
  for (const button of buttons) {
    button.addEventListener("click", () => activate(button));
    button.addEventListener("keydown", event => {
      const currentIndex = buttons.indexOf(button);
      let nextIndex = currentIndex;
      if (event.key === "ArrowRight") nextIndex = (currentIndex + 1) % buttons.length;
      else if (event.key === "ArrowLeft") nextIndex = (currentIndex - 1 + buttons.length) % buttons.length;
      else if (event.key === "Home") nextIndex = 0;
      else if (event.key === "End") nextIndex = buttons.length - 1;
      else return;
      event.preventDefault();
      activate(buttons[nextIndex], { focus: true });
    });
  }
  return buttons;
}
