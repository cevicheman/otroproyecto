
const map = L.map('map').setView([-2.1709, -79.9218], 13);
L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
  maxZoom: 19,
  attribution: '&copy; OpenStreetMap contributors'
}).addTo(map);

const api = async (url, opts={}) => {
  const r = await fetch(url, opts);
  if (!r.ok) throw new Error(await r.text());
  return await r.json();
};

const origenSel = document.getElementById('origenSelect');
const tipoSel = document.getElementById('tipo');
const kInput = document.getElementById('k');
const btnInit = document.getElementById('btnInit');
const btnBuscar = document.getElementById('btnBuscar');
const btnGeo = document.getElementById('btnGeo');
const latI = document.getElementById('lat');
const lonI = document.getElementById('lon');

let fwReady = false;

async function loadOptions(){
  const ub = await api('/api/ubicaciones');
  origenSel.innerHTML = '<option value="">—</option>' + ub.ubicaciones.map(n=>`<option value="${n}">${n}</option>`).join('');
  const ts = await api('/api/tipos_servicio');
  tipoSel.innerHTML = ts.tipos.map(t=>`<option value="${t}">${t}</option>`).join('');
}
loadOptions();

btnGeo.addEventListener('click', ()=>{
  if (!navigator.geolocation){ alert('Geolocalización no disponible'); return; }
  navigator.geolocation.getCurrentPosition(pos=>{
    const {latitude, longitude} = pos.coords;
    latI.value = latitude.toFixed(6);
    lonI.value = longitude.toFixed(6);
    map.setView([latitude, longitude], 15);
    L.marker([latitude, longitude]).addTo(map).bindPopup('Tu ubicación').openPopup();
  }, err => alert('No se pudo obtener ubicación: '+err.message), {enableHighAccuracy:true, timeout:10000});
});

btnInit.addEventListener('click', async ()=>{
  btnInit.disabled = true;
  btnInit.textContent = 'Preparando...';
  try{
    const controller = new AbortController();
    // hasta 5 minutos para permitir Overpass + FW
    const t = setTimeout(()=>controller.abort('timeout'), 300000);
    const res = await api('/api/init', {
      method:'POST',
      headers:{'Content-Type':'application/json'},
      body: JSON.stringify({ solo_ceibos: true }),
      signal: controller.signal
    });
    clearTimeout(t);
    if (res.error) throw new Error(res.error);
    fwReady = true;
    btnBuscar.disabled = false;
    alert(`Listo: ${res.num_nodos} nodos, ${res.num_aristas} aristas`);
  }catch(e){
    alert('Error preparando la red: '+e.message);
  }finally{
    btnInit.disabled = false;
    btnInit.textContent = 'Preparar red';
  }
});

btnBuscar.addEventListener('click', async ()=>{
  try{
    if (!fwReady) { alert('Primero prepara la red'); return; }
    let lat=parseFloat(latI.value), lon=parseFloat(lonI.value);
    const ref = origenSel.value;
    if ((!lat || !lon) && ref){
      alert('Ingresa lat/lon o usa "Usar mi ubicación"');
      return;
    }
    const tipo = tipoSel.value;
    const k = parseInt(kInput.value || '3', 10);
    const res = await api('/api/buscar', {
      method:'POST',
      headers:{'Content-Type':'application/json'},
      body: JSON.stringify({ lat, lon, tipo, k })
    });
    if (res.error) throw new Error(res.error);
    res.resultados.forEach((r, idx)=>{
      const line = L.polyline(r.ruta.map(p=>[p[1], p[0]]), {weight: idx===0?5:3}).addTo(map);
      L.marker([r.servicio.lat, r.servicio.lon]).addTo(map).bindPopup(`${r.servicio.nombre}<br>${r.distancia_km.toFixed(2)} km, ${r.tiempo_min.toFixed(1)} min`);
    });
  }catch(e){
    alert('Error buscando: '+e.message);
  }
});
