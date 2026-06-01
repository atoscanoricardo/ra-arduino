const express = require('express');
const cors = require('cors');
const path = require('path');
const { exec } = require('child_process');
const os = require('os');
const fs = require('fs');

const app = express();
const PORT = 4000;

app.use(cors());
app.use(express.json());

// Servimos el Front-End y los Modelos
app.use(express.static(path.join(__dirname, '../app')));
app.use('/output', express.static(path.join(__dirname, '../output')));

function getLocalIP() {
    const interfaces = os.networkInterfaces();
    for (const name of Object.keys(interfaces)) {
        for (const iface of interfaces[name]) {
            if (iface.family === 'IPv4' && !iface.internal) return iface.address;
        }
    }
    return 'localhost';
}

const localIP = getLocalIP();

// API para listar modelos dinámicamente (Local)
app.get('/api/models', (req, res) => {
    const outputDir = path.resolve(__dirname, '../output');
    try {
        const files = fs.readdirSync(outputDir).filter(f => f.endsWith('.glb'));
        res.json({ models: files });
    } catch (e) {
        res.json({ models: [] });
    }
});

// Arrancamos en HTTP normal para estabilidad local
app.listen(PORT, '0.0.0.0', () => {
    console.log(`\n🚀 SERVIDOR LOCAL (HTTP) ACTIVO`);
    console.log(`-------------------------------------------`);
    console.log(`💻 PC:     http://localhost:${PORT}`);
    console.log(`📱 MÓVIL:  http://${localIP}:${PORT}`);
    console.log(`-------------------------------------------`);
    console.log(`⚠️  Usa Vercel para obtener un link HTTPS seguro.\n`);
});
