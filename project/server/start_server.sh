#!/bin/zsh

# Mata cualquier cosa que esté en el puerto 4000 (nuevo puerto estándar)
echo "--- Limpiando puerto 4000 ---"
lsof -ti :4000 | xargs kill -9 2>/dev/null || echo "No hay procesos en 4000"

# Levanta el servidor Node.js
echo "--- Iniciando Servidor Web (Puerto 4000) ---"
cd "/Users/kikret/Documents/develop/ra-arduino/project/server"
NODE_NO_WARNINGS=1 node web_server.js &

# Da un margen para que suba
sleep 3

# Valida si está respondiendo
echo "--- Validando API /api/models ---"
curl -s -I http://localhost:4000/api/models | head -n 1

echo "\n--- TODO LISTO ---"
echo "Abre en tu navegador: http://localhost:4000"
echo "O desde tu celular usando la IP local que aparecerá arriba.\n"
