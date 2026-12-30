// El mes en pantalla y los días elegidos viven aquí. A la aplicación solo se le manda lo que la persona decide.
export default function ({ parentElement, data, setTriggerValue }) {
    const raiz = parentElement.querySelector(".cal");
    const estado = (raiz.estado ??= { mes: data.hoy.slice(0, 7), a: null, b: null });
    const marcas = new Map(data.marcas.map((m) => [m.fecha, m]));
    const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
    const dia = (s) => new Date(s + "T12:00");
    const corto = (s) => dia(s).toLocaleDateString("es-ES", { weekday: "short", day: "numeric", month: "short" });
    const notasDe = (k) => data.notas.filter((n) => n.fecha === k);
    const conSigno = (v) => (v > 0 ? "+" : "") + v + " %";

    function nuevo(padre, etiqueta, clase, texto) {
        const e = document.createElement(etiqueta);
        if (clase) e.className = clase;
        if (texto !== undefined) e.textContent = texto;
        padre.append(e);
        return e;
    }

    function elegidos() {
        const salida = [];
        if (!estado.a) return salida;
        for (const d = dia(estado.a); iso(d) <= (estado.b || estado.a); d.setDate(d.getDate() + 1)) salida.push(iso(d));
        return salida;
    }

    function otroMes(paso) {
        const d = dia(estado.mes + "-01");
        d.setMonth(d.getMonth() + paso);
        estado.mes = iso(d).slice(0, 7);
        dibujar();
    }

    function dibujar() {
        raiz.textContent = "";
        const primero = dia(estado.mes + "-01"), sel = elegidos();
        const mes = nuevo(raiz, "div", "mes");
        const nav = nuevo(mes, "div", "nav");
        const antes = nuevo(nav, "button", "", "‹");
        antes.setAttribute("aria-label", "Mes anterior");
        antes.onclick = () => otroMes(-1);
        nuevo(nav, "b", "", primero.toLocaleDateString("es-ES", { month: "long", year: "numeric" }));
        const despues = nuevo(nav, "button", "", "›");
        despues.setAttribute("aria-label", "Mes siguiente");
        despues.onclick = () => otroMes(1);

        const rejilla = nuevo(mes, "div", "rej");
        for (const x of "LMXJVSD") nuevo(rejilla, "div", "cab", x);
        for (let i = 0; i < (primero.getDay() + 6) % 7; i++) nuevo(rejilla, "div");
        const ultimo = new Date(primero.getFullYear(), primero.getMonth() + 1, 0).getDate();
        for (let n = 1; n <= ultimo; n++) {
            const d = new Date(primero.getFullYear(), primero.getMonth(), n, 12), k = iso(d), m = marcas.get(k);
            const casilla = nuevo(rejilla, "button",
                ["dia", d.getDay() === 0 ? "dom" : "", k === data.hoy ? "hoy" : "", m?.tipo ?? "",
                    sel.includes(k) ? "sel" : ""].join(" "));
            casilla.dataset.fecha = k;
            casilla.setAttribute("aria-pressed", sel.includes(k));
            nuevo(casilla, "span", "", n);
            if (m?.extra_pct) nuevo(casilla, "span", "pct", conSigno(m.extra_pct));
            if (m) {
                nuevo(casilla, "small", "", m.nombre);
                casilla.title = m.nombre;
            }
            const apuntes = notasDe(k);
            if (apuntes.length) nuevo(casilla, "span", "puntos", "•".repeat(Math.min(apuntes.length, 3)));
            casilla.onclick = () => {
                if (!estado.a || estado.b || k < estado.a) { estado.a = k; estado.b = null; }
                else if (k === estado.a) estado.a = null;
                else estado.b = k;
                dibujar();
            };
        }
        const leyenda = nuevo(mes, "div", "ley");
        for (const [clase, texto] of [["festivo", "Festivo (sin reparto)"], ["especial", "Día especial"],
            ["cerrado", "Cerrado"]]) {
            const e = nuevo(leyenda, "span");
            nuevo(e, "i", clase);
            e.append(texto);
        }
        panel(sel);
    }

    function panel(sel) {
        const p = nuevo(raiz, "div", sel.length ? "panel abierto" : "panel");
        if (!sel.length) {
            p.textContent = "Pulsa un día para verlo. Para un rango, pulsa el primero y después el último.";
            return;
        }
        const volver = nuevo(p, "button", "volver", "‹ Volver al mes");
        volver.onclick = () => { estado.a = estado.b = null; dibujar(); };
        const m = marcas.get(sel[0]);
        let pct = m?.extra_pct ?? 0;
        nuevo(p, "b", "", sel.length === 1 ? corto(sel[0])
            : `Del ${corto(sel[0])} al ${corto(sel.at(-1))} (${sel.length} días)`);
        const hasta = nuevo(nuevo(p, "label", "hasta", "Hasta: "), "input");
        Object.assign(hasta, { type: "date", min: sel[0], value: sel.at(-1) });
        hasta.onchange = () => { estado.b = hasta.value > estado.a ? hasta.value : null; dibujar(); };
        const festivos = sel.filter((k) => marcas.get(k)?.tipo === "festivo");
        if (festivos.length) nuevo(p, "div", "nota", festivos.map((k) => "Festivo: " + marcas.get(k).nombre).join(" · "));

        const fichas = nuevo(p, "div", "fila");
        const otro = document.createElement("input");
        const marcarFicha = () => {
            for (const c of fichas.children) c.classList.toggle("si", Number(c.dataset.v) === pct);
        };
        for (const v of [-25, -10, 0, 10, 25, 50]) {
            const c = nuevo(fichas, "button", "", v ? conSigno(v) : "Normal");
            c.dataset.v = v;
            c.onclick = () => { pct = v; otro.value = v; marcarFicha(); };
        }
        const campos = nuevo(p, "div", "fila");
        const etiqueta = nuevo(campos, "label", "", "Otro: ");
        Object.assign(otro, { type: "number", min: -90, max: 300, step: 5, value: pct });
        otro.oninput = () => { pct = Number(otro.value); marcarFicha(); };
        etiqueta.append(otro, " %");
        const nombre = nuevo(campos, "input", "nom");
        nombre.placeholder = "Nombre (opcional), por ejemplo Carnaval";
        nombre.maxLength = 60;
        nombre.value = m && m.tipo !== "festivo" ? m.nombre : "";
        marcarFicha();

        const botones = nuevo(p, "div", "fila");
        const mandar = (accion, mas = {}) => {
            const orden = { accion, desde: sel[0], hasta: sel.at(-1), pct, nombre: nombre.value, ...mas };
            if (!accion.includes("nota")) estado.a = estado.b = null;      // al apuntar, el día sigue abierto
            setTriggerValue("orden", orden);
        };
        for (const [accion, texto, clase] of [["marcar", "Guardar", "si"], ["cerrar", "Cerramos", ""],
            ["quitar", "Quitar lo mío", ""], ...(festivos.length ? [["sin_festivo", "No es festivo", ""]] : [])]) {
            nuevo(botones, "button", clase, texto).onclick = () => mandar(accion);
        }

        nuevo(p, "b", "titulo", "Notas");
        for (const k of sel) {
            for (const n of notasDe(k)) {
                const linea = nuevo(p, "div", "apunte");
                nuevo(linea, "span", "", sel.length === 1 ? n.texto : `${corto(k)}: ${n.texto}`);
                const quitar = nuevo(linea, "button", "", "×");
                quitar.setAttribute("aria-label", "Quitar la nota");
                quitar.onclick = () => mandar("quitar_nota", { nota: n.id });
            }
        }
        const nueva = nuevo(p, "form", "fila");
        const texto = nuevo(nueva, "input", "nom");
        Object.assign(texto, { placeholder: "Grupo, proveedor que viene, obra en la calle…", maxLength: 200 });
        nuevo(nueva, "button", "", "Añadir nota");
        nueva.onsubmit = (e) => {
            e.preventDefault();
            if (texto.value.trim()) mandar("nota", { texto: texto.value });
        };
        nuevo(p, "div", "nota", "Las notas no cambian el cálculo de pedidos. El tanto por ciento, sí.");
    }

    dibujar();
}
