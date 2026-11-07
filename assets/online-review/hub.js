const frame = document.querySelector("#review");
const tabs = document.querySelector("#videos");
let selected = null;
let courses = [];
let signature = "";

function chooseVideo(id) {
  selected = id;
  frame.src = `lesson/${id}/`;
  history.replaceState(null, "", `#${id}`);
  renderTabs();
}

function renderTabs() {
  const nextSignature = JSON.stringify([selected, courses]);
  if (nextSignature === signature) return;
  signature = nextSignature;
  tabs.replaceChildren(
    ...courses.map((course) => {
      const tab = document.createElement("button");
      tab.type = "button";
      tab.textContent = `${course.title}${course.count ? ` · ${course.count}` : ""}`;
      tab.setAttribute("aria-pressed", String(course.id === selected));
      tab.onclick = () => {
        if (course.id !== selected) chooseVideo(course.id);
      };
      return tab;
    }),
  );
}

async function refresh() {
  const error = document.querySelector("#load-error");
  try {
    const response = await fetch("api/catalog", { cache: "no-store" });
    if (!response.ok) throw new Error();
    const data = await response.json();
    courses = data.courses;
    document.title = `${data.title} · 逐帧`;
    document.querySelector("#project-title").textContent = data.title;
    if (selected === null) {
      const linked = location.hash.slice(1);
      chooseVideo(
        courses.some((course) => course.id === linked) ? linked : courses[0].id,
      );
    } else {
      renderTabs();
    }
    error.hidden = true;
  } catch {
    error.hidden = false;
  }
}
refresh();
setInterval(refresh, 4000);
