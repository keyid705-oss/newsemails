// Minimal client-side helpers. No sensitive data or secrets belong here.

document.addEventListener("DOMContentLoaded", function () {
  var sendBtn = document.getElementById("send-news-btn");
  var sendForm = sendBtn ? sendBtn.closest("form") : null;

  if (sendForm) {
    sendForm.addEventListener("submit", function (e) {
      var subject = sendForm.querySelector("#subject");
      var message = sendForm.querySelector("#message");

      if (!subject.value.trim() || !message.value.trim()) {
        return; // let native "required" validation handle it
      }

      var confirmed = window.confirm(
        "Send this newsletter to every subscribed user? This cannot be undone."
      );
      if (!confirmed) {
        e.preventDefault();
        return;
      }

      sendBtn.disabled = true;
      sendBtn.textContent = "Sending...";
    });
  }

  // Auto-dismiss flash messages after a few seconds.
  var flashes = document.querySelectorAll(".flash");
  flashes.forEach(function (el) {
    setTimeout(function () {
      el.style.transition = "opacity 0.4s ease";
      el.style.opacity = "0";
      setTimeout(function () {
        el.remove();
      }, 400);
    }, 6000);
  });
});
