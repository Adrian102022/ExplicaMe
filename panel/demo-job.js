export const DEMO = {
 "id": "demo-proyectil",
 "problem": "Un balón se lanza desde el suelo con una velocidad de 20 m/s y un ángulo de 40° sobre la horizontal. Calcula el tiempo de vuelo, la altura máxima y el alcance. Usa g = 9,8 m/s².",
 "status": "rendered",
 "detail": "Demo con datos del motor local. MP4 de ENSAYO (voz SAPI): falta voz ElevenLabs para publicar.",
 "results": {
  "vx": 15.32,
  "vy0": 12.86,
  "t_apex": 1.31,
  "h_max": 8.43,
  "t_flight": 2.62,
  "range": 40.2
 },
 "steps": [
  {
   "id": "vx",
   "title": "Componente horizontal",
   "formula": "vx = v0·cos(θ)",
   "substitution": "20·cos(40°)",
   "value": 15.32,
   "unit": "m/s"
  },
  {
   "id": "vy",
   "title": "Componente vertical inicial",
   "formula": "vy0 = v0·sin(θ)",
   "substitution": "20·sin(40°)",
   "value": 12.86,
   "unit": "m/s"
  },
  {
   "id": "t_apex",
   "title": "Tiempo hasta el punto más alto",
   "formula": "t↑ = vy0 / g",
   "substitution": "12.86 / 9.8",
   "value": 1.31,
   "unit": "s"
  },
  {
   "id": "h_max",
   "title": "Altura máxima",
   "formula": "h = h0 + vy0² / (2g)",
   "substitution": "0 + 12.86² / (2·9.8)",
   "value": 8.43,
   "unit": "m"
  },
  {
   "id": "t_flight",
   "title": "Tiempo de vuelo",
   "formula": "h0 + vy0·t − ½gt² = 0",
   "substitution": "t = (vy0 + √(vy0² + 2g·h0)) / g",
   "value": 2.62,
   "unit": "s"
  },
  {
   "id": "range",
   "title": "Alcance horizontal",
   "formula": "x = vx·t",
   "substitution": "15.32·2.62",
   "value": 40.2,
   "unit": "m"
  }
 ],
 "script": "¿Hasta dónde llega un balón lanzado a veinte metros por segundo, con cuarenta grados? Primero, descompón la velocidad. La horizontal vale quince coma tres metros por segundo y no cambia. La vertical empieza en doce coma nueve, pero la gravedad le quita nueve coma ocho cada segundo. Llega arriba cuando la vertical se anula: al cabo de uno coma tres segundos. Ahí está la altura máxima: ocho coma cuatro metros. Bajar lleva el mismo tiempo, así que el vuelo dura dos coma seis segundos. Multiplica ese tiempo por la velocidad horizontal y obtienes el alcance: cuarenta coma dos metros. Dos movimientos independientes, una sola trayectoria.",
 "history": [
  "Demo cargada"
 ]
};
