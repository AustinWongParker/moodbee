// The flying bee (js/bee-flight.js) loops around the page's main title, as it does around the dashboard's
// greeting. A page opts in with one line: import "../title-bee.js";
import { flyAround } from "./bee-flight.js";

const title = document.querySelector("main h1");
if (title) {
  // The words go in their own span, so a page that changes its title sets that span's text and keeps the bee:
  //   (title.querySelector(".title-bee__words") || title).textContent = "...";
  if (!title.querySelector(".title-bee__words")) {
    const words = document.createElement("span");
    words.className = "title-bee__words";
    words.append(...title.childNodes);
    title.append(words);
  }
  title.style.display = "inline-block";  // as wide as its words, so the loop hugs them
  flyAround(title);
}
