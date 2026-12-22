// Dicta en un cuadro de texto con el reconocimiento de voz del navegador. No manda nada a la aplicación: solo
// escribe en el cuadro, y la persona lo lee, lo corrige y pulsa Enter.
const PARADO = "🎙️ Dictar", ESCUCHANDO = "■ Parar";
const FALLOS = {
    "not-allowed": "El navegador no tiene permiso para usar el micrófono. Dáselo en el candado de la barra de direcciones.",
    "audio-capture": "No se encuentra ningún micrófono.",
    "no-speech": "No se ha oído nada. Prueba otra vez.",
    "aborted": "",
};
const SIN_DICTADO = "Este navegador no puede dictar aquí. Usa el micrófono del teclado del móvil o, en Windows, Win + H.";

export default function ({ parentElement, data }) {
    const boton = parentElement.querySelector("button"), aviso = parentElement.querySelector("span");
    const Reconocedor = window.SpeechRecognition || window.webkitSpeechRecognition;
    const cuadro = () => document.querySelector(`.st-key-${data.cuadro} textarea`);
    let voz = null, enElEquipo = false;

    // Si el navegador ya puede hacerlo sin mandar la voz fuera, se le pide así.
    Reconocedor?.available?.({ langs: [data.idioma], processLocally: true })
        .then((r) => { enElEquipo = r === "available"; }).catch(() => {});

    function escribir(texto) {
        const c = cuadro();
        if (!c || c.disabled) return voz?.abort();
        // React solo se entera si el valor se pone por debajo de él y después se avisa del cambio.
        Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(c, texto.slice(0, data.maximo));
        c.dispatchEvent(new Event("input", { bubbles: true }));
    }

    function parado() {
        voz = null;
        boton.textContent = PARADO;
        boton.setAttribute("aria-pressed", "false");
    }

    boton.onclick = () => {
        aviso.textContent = "";
        if (voz) return voz.stop();
        if (!Reconocedor) { aviso.textContent = SIN_DICTADO; return; }
        const c = cuadro();
        if (!c || c.disabled) return;
        const antes = c.value.trim() ? c.value.trimEnd() + " " : "";
        voz = new Reconocedor();
        voz.lang = data.idioma;
        voz.interimResults = true;
        voz.continuous = !/Android/i.test(navigator.userAgent);     // en Android repite lo dicho si no para sola
        if (enElEquipo) voz.processLocally = true;
        voz.onresult = (e) => escribir(antes + Array.from(e.results, (r) => r[0].transcript.trim()).join(" "));
        voz.onerror = (e) => { aviso.textContent = FALLOS[e.error] ?? SIN_DICTADO; };
        voz.onend = () => { parado(); cuadro()?.focus(); };
        boton.textContent = ESCUCHANDO;
        boton.setAttribute("aria-pressed", "true");
        try { voz.start(); } catch { parado(); aviso.textContent = SIN_DICTADO; }
    };
    return () => { if (voz) { voz.onresult = voz.onend = voz.onerror = null; voz.abort(); } };
}
