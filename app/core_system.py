
from dataclasses import dataclass
from typing import Dict, List, Tuple, Optional
import os, math, requests

@dataclass
class ServicioEmergencia:
    nombre: str
    tipo: str
    coordenadas: Tuple[float, float]
    telefono: str
    especialidad: str = ""
    zona: str = ""

class DescargadorRed:
    def __init__(self):
        self.endpoints = [
            os.getenv("OVERPASS_URL", "").strip() or "https://overpass.kumi.systems/api/interpreter",
            "https://overpass-api.de/api/interpreter",
        ]
        # BBox Ceibos–ESPOL (ajusta según necesites)
        self.bbox = [-2.19, -79.97, -2.142, -79.920]

    def _query(self, bbox):
        b = bbox
        return f"""
[out:json][timeout:120];
way
 ["highway"~"^(motorway|trunk|primary|secondary|tertiary|residential|unclassified|service|living_street|motorway_link|trunk_link|primary_link|secondary_link|tertiary_link)$"]
 ({b[0]},{b[1]},{b[2]},{b[3]});
out tags geom;
"""

    def descargar(self, solo_ceibos=True) -> Dict:
        q = self._query(self.bbox)
        last_err = None
        for base in self.endpoints:
            try:
                r = requests.post(base, data={"data": q}, timeout=120, headers={'User-Agent':'EmergencyWeb/1.0'})
                if r.status_code == 200:
                    return r.json()
                last_err = f"{base} status={r.status_code}"
            except Exception as e:
                last_err = f"{base} err={e}"
        raise RuntimeError(f"Overpass fallo: {last_err}")

    def _haversine_km(self, a: Tuple[float,float], b: Tuple[float,float]) -> float:
        lat1, lon1 = a; lat2, lon2 = b
        R = 6371.0
        dlat = math.radians(lat2-lat1); dlon = math.radians(lon2-lon1)
        x = math.sin(dlat/2)**2 + math.cos(math.radians(lat1))*math.cos(math.radians(lat2))*math.sin(dlon/2)**2
        return 2*R*math.atan2(x**0.5, (1-x)**0.5)

    def procesar(self, data_osm: Dict, max_nodos:int=5000) -> Dict:
        # Downsampling a ~5k nodos: calcula step para aproximarse a max_nodos
        total_points = 0
        for el in data_osm.get("elements", []):
            if el.get("type")=="way" and "geometry" in el:
                total_points += len(el["geometry"])
        objetivo = max(500, max_nodos - 150)
        step = 1
        if total_points > objetivo:
            from math import ceil
            step = max(1, ceil((total_points*1.1)/objetivo))

        nodos: Dict[str, Tuple[float,float]] = {}
        aristas: List[Tuple[str,str,float]] = []
        coord2id: Dict[str,str] = {}
        nid = 0

        def nid_for(lat, lon):
            nonlocal nid
            key=f"{lat:.6f},{lon:.6f}"
            if key not in coord2id:
                coord2id[key]=f"n{nid}"; nodos[coord2id[key]]=(lat,lon); nid+=1
            return coord2id[key]

        for el in data_osm.get("elements", []):
            if el.get("type")!="way" or "geometry" not in el: continue
            geom = el["geometry"]
            tags = el.get("tags", {})
            oneway = str(tags.get("oneway","no")).lower()
            junction = str(tags.get("junction","")).lower()
            mode="both"
            if oneway in ("yes","true","1"): mode="forward"
            elif oneway=="-1": mode="backward"
            elif junction=="roundabout": mode="forward"
            seq=[]
            for idx,p in enumerate(geom):
                if (step>1) and (idx%step!=0) and (idx!=len(geom)-1):
                    continue
                seq.append(nid_for(p["lat"], p["lon"]))
            for i in range(len(seq)-1):
                a,b=seq[i],seq[i+1]
                if a==b: continue
                d=max(self._haversine_km(nodos[a], nodos[b]), 0.01)
                if mode in ("both","forward"): aristas.append((a,b,d))
                if mode in ("both","backward"): aristas.append((b,a,d))
        return {"nodos": nodos, "aristas": aristas}

class SistemaRutasEmergenciaGuayaquil:
    def __init__(self):
        self.servicios_emergencia = self._servicios()
        self.ubicaciones_referencia = self._ubicaciones()
        self.red_vial=None
        self.fw_preparado=False
        self.descargador=DescargadorRed()

    def _servicios(self):
        return {
            "Hospital":[
                ServicioEmergencia("Hospital del IESS Los Ceibos","Hospital",(-2.175396,-79.941602),"(04) 380-5130","Público"),
                ServicioEmergencia("InterHospital","Hospital",(-2.180693,-79.945202),"(04) 375-0000","Privado")
            ],
            "Bomberos":[
                ServicioEmergencia("Cuartel Bomberos #5","Bomberos",(-2.16239,-79.92644),"(04) 371-4840","", "Ceibos")
            ],
            "Policía":[
                ServicioEmergencia("UPC Los Ceibos","Policía",(-2.16567,-79.93697),"911","", "Los Ceibos"),
                ServicioEmergencia("UPC Los Ceibos 2","Policía",(-2.151886,-79.952468),"911","", "Los Ceibos")
            ]
        }

    def _ubicaciones(self):
        return {
            "ESPOL": (-2.1448,-79.9663),
            "FADCOM ESPOL": (-2.144132,-79.962161),
            "FIEC ESPOL": (-2.144503,-79.968048),
            "Los Ceibos": (-2.1672,-79.9378),
            "Riocentro Ceibos": (-2.177456,-79.943431),
            "Las Cumbres": (-2.157333,-79.946304),
            "Colinas de los Ceibos": (-2.163287,-79.945786),
        }

    # --- proyección/split para conectar puntos arbitrarios (servicios/origen) ---
    def _latlon_to_xy(self, lat, lon, lat0=None):
        R=6371.0
        if lat0 is None: lat0=lat
        x=math.radians(lon)*R*math.cos(math.radians(lat0))
        y=math.radians(lat)*R
        return x,y
    def _xy_to_latlon(self, x,y,lat0):
        R=6371.0
        lat=math.degrees(y/R)
        lon=math.degrees(x/(R*math.cos(math.radians(lat0))))
        return lat,lon
    def _nearest_edge_projection(self, point_latlon):
        if not self.red_vial or not self.red_vial.get("aristas"): return None
        px,py=self._latlon_to_xy(point_latlon[0], point_latlon[1], point_latlon[0])
        best=(None,None,None,None,None,float("inf"))
        nodos=self.red_vial["nodos"]
        for (u,v,_w) in self.red_vial["aristas"]:
            a_lat,a_lon=nodos[u]; b_lat,b_lon=nodos[v]
            ax,ay=self._latlon_to_xy(a_lat,a_lon,point_latlon[0])
            bx,by=self._latlon_to_xy(b_lat,b_lon,point_latlon[0])
            vx,vy=bx-ax,by-ay; wx,wy=px-ax,py-ay
            denom=vx*vx+vy*vy
            if denom<=1e-12: t=0.0; qx,qy=ax,ay
            else:
                t=(wx*vx+wy*vy)/denom
                t=0.0 if t<0 else (1.0 if t>1 else t)
                qx,qy=ax+t*vx, ay+t*vy
            dx,dy=px-qx,py-qy; d=(dx*dx+dy*dy)**0.5
            if d<best[5]:
                q_lat,q_lon=self._xy_to_latlon(qx,qy,point_latlon[0])
                best=(u,v,t,q_lat,q_lon,d)
        return best
    def _split_edge_and_connect_point(self, point_latlon, node_id_prefix="snap"):
        res=self._nearest_edge_projection(point_latlon)
        if not res: return None, None
        u,v,t,q_lat,q_lon,d_pt=res
        new_id=f"{node_id_prefix}_{len(self.red_vial['nodos'])}"
        self.red_vial["nodos"][new_id]=(q_lat,q_lon)
        dir_set={(a,b) for (a,b,_w) in self.red_vial["aristas"]}
        d_uq=self.descargador._haversine_km(self.red_vial["nodos"][u], (q_lat,q_lon))
        d_qv=self.descargador._haversine_km((q_lat,q_lon), self.red_vial["nodos"][v])
        if (u,v) in dir_set:
            self.red_vial["aristas"].append((u,new_id,max(d_uq,0.01)))
            self.red_vial["aristas"].append((new_id,v,max(d_qv,0.01)))
        if (v,u) in dir_set:
            self.red_vial["aristas"].append((v,new_id,max(d_qv,0.01)))
            self.red_vial["aristas"].append((new_id,u,max(d_uq,0.01)))
        d_conn=max(self.descargador._haversine_km(point_latlon,(q_lat,q_lon)),0.01)
        return new_id, d_conn

    def cargar_red_vial(self, solo_ceibos=True):
        data = self.descargador.descargar(solo_ceibos)
        self.red_vial = self.descargador.procesar(data, max_nodos=5000)
        # integrar servicios y referencias (snap a la red)
        for tipo, lista in self.servicios_emergencia.items():
            for s in lista:
                sid=f"servicio_{s.nombre.replace(' ','_')}"
                self.red_vial["nodos"][sid]=s.coordenadas
                node, d = self._split_edge_and_connect_point(s.coordenadas, node_id_prefix="snap")
                if node:
                    self.red_vial["aristas"].append((sid, node, d))
                    self.red_vial["aristas"].append((node, sid, d))
        for nombre, coords in self.ubicaciones_referencia.items():
            rid=f"ref_{nombre.replace(' ','_')}"
            self.red_vial["nodos"][rid]=coords
            node, d = self._split_edge_and_connect_point(coords, node_id_prefix="snap")
            if node and node!=rid:
                self.red_vial["aristas"].append((rid, node, min(d,0.5)))
                self.red_vial["aristas"].append((node, rid, min(d,0.5)))
        return True

    def preparar_floyd_warshall(self):
        if not self.red_vial: return False
        nodos=list(self.red_vial["nodos"].keys())
        self.nodo_a_indice={n:i for i,n in enumerate(nodos)}
        self.indice_a_nodo={i:n for n,i in self.nodo_a_indice.items()}
        n=len(nodos); INF=float("inf")
        self.matriz_distancias=[[INF]*n for _ in range(n)]
        self.matriz_sucesores=[[None]*n for _ in range(n)]
        for i in range(n):
            self.matriz_distancias[i][i]=0.0; self.matriz_sucesores[i][i]=i
        for u,v,peso in self.red_vial["aristas"]:
            if u in self.nodo_a_indice and v in self.nodo_a_indice:
                i=self.nodo_a_indice[u]; j=self.nodo_a_indice[v]
                if peso<self.matriz_distancias[i][j]:
                    self.matriz_distancias[i][j]=peso; self.matriz_sucesores[i][j]=j
        # Seguridad: FW O(n^3) — evita ejecuciones enormes en free tiers
        if n>2200:
            return False
        for k in range(n):
            for i in range(n):
                dik=self.matriz_distancias[i][k]
                if dik==INF: continue
                row_k=self.matriz_distancias[k]
                suc_k=self.matriz_sucesores[k]
                dist_i=self.matriz_distancias[i]
                suc_i=self.matriz_sucesores[i]
                for j in range(n):
                    nd=dik+row_k[j]
                    if nd<dist_i[j]:
                        dist_i[j]=nd; suc_i[j]=suc_k[j]
        self.fw_preparado=True
        return True

    def _encontrar_nodo_mas_cercano(self, coord: Tuple[float,float]) -> Optional[str]:
        mejor=None; md=float("inf")
        for nid, c in self.red_vial["nodos"].items():
            if nid.startswith("servicio_") or nid.startswith("ref_"): continue
            d=self.descargador._haversine_km(coord, c)
            if d<md: md=d; mejor=nid
        return mejor

    def obtener_ruta(self, origen:str, destino:str):
        if not self.fw_preparado: return None
        if origen not in self.nodo_a_indice or destino not in self.nodo_a_indice: return None
        i=self.nodo_a_indice[origen]; j=self.nodo_a_indice[destino]
        if self.matriz_sucesores[i][j] is None: return None
        ruta=[i]; cur=i
        while cur!=j:
            cur=self.matriz_sucesores[cur][j]
            if cur is None: return None
            ruta.append(cur)
        ruta_nodos=[self.indice_a_nodo[idx] for idx in ruta]
        coords=[[self.red_vial["nodos"][n][1], self.red_vial["nodos"][n][0]] for n in ruta_nodos]
        dist=self.matriz_distancias[i][j]
        tmin=(dist/25.0)*60.0
        return {"ruta_nodos": ruta_nodos, "coordenadas": coords, "distancia_km": dist, "tiempo_min": tmin}

    def encontrar_servicios_cercanos(self, coord: Tuple[float,float], tipo: str, max_resultados:int=3):
        if not self.fw_preparado or tipo not in self.servicios_emergencia: return []
        origen=self._encontrar_nodo_mas_cercano(coord)
        if not origen: return []
        res=[]
        for s in self.servicios_emergencia[tipo]:
            sid=f"servicio_{s.nombre.replace(' ','_')}"
            if sid not in self.nodo_a_indice: continue
            r=self.obtener_ruta(origen, sid)
            if not r: continue
            res.append({"servicio": s, "distancia_km": r["distancia_km"], "tiempo_min": r["tiempo_min"], "ruta_coordenadas": r["coordenadas"], "ruta_nodos": r["ruta_nodos"]})
        res.sort(key=lambda x:x["distancia_km"])
        return res[:max_resultados]
