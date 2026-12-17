import { initializeApp } from "https://www.gstatic.com/firebasejs/13.5.1/firebase-app.js";
import { GoogleAuthProvider, inMemoryPersistence, initializeAuth, browserPopupRedirectResolver,
         signInWithPopup, signOut } from "https://www.gstatic.com/firebasejs/13.5.1/firebase-auth.js";

const app = initializeApp(JSON.parse(document.getElementById("firebase-config").textContent));
const auth = initializeAuth(app, { persistence: inMemoryPersistence, popupRedirectResolver: browserPopupRedirectResolver });
const button = document.getElementById("google");
const errorBox = document.getElementById("error");

button.disabled = false;
button.addEventListener("click", async () => {
  button.disabled = true;
  button.classList.add("is-loading");
  errorBox.classList.add("d-none");
  try {
    const provider = new GoogleAuthProvider();
    provider.setCustomParameters({ prompt: "select_account" });
    const { user } = await signInWithPopup(auth, provider);
    const response = await fetch("/auth/firebase/", {
      method: "POST",
      headers: { "X-CSRFToken": document.querySelector("[name=csrfmiddlewaretoken]").value },
      body: new URLSearchParams({ id_token: await user.getIdToken() }),
    });
    await signOut(auth);
    if (!response.ok) {
      const data = await response.json().catch(() => ({}));
      throw new Error(data.error || "Sign-in failed. Reload the page and try again.");
    }
    window.location.assign("/");
  } catch (error) {
    errorBox.textContent = error.message;
    errorBox.classList.remove("d-none");
    button.classList.remove("is-loading");
    button.disabled = false;
  }
});
