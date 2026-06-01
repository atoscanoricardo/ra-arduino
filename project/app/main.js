const ICONS = {
    arduino: '🟢', resistor: '🟠', capacitor: '🔵', battery: '🔋',
    led: '💡', multimeter: '📏', soldering: '🔥', default: '⚙️'
};

function getIcon(name) {
    const n = name.toLowerCase();
    for (const key of Object.keys(ICONS)) {
        if (n.includes(key)) return ICONS[key];
    }
    return ICONS.default;
}

let allModels = [];
let activeItem = null;
let currentQuality = 'standard';
let currentFilename = '';

function setGlobalQuality(q) {
    currentQuality = q;
    document.querySelectorAll('.q-btn-pc').forEach(b => {
        const isMatch = (b.textContent.toLowerCase() === q) || (b.textContent === 'STD' && q === 'standard');
        b.classList.toggle('active', isMatch);
    });
    if (currentFilename) {
        updateViewerSource();
    }
}

function formatLabel(filename) {
    return filename.replace('.glb', '').replace(/_/g, ' ').replace(/\b\w/g, c => c.toUpperCase());
}

function updateViewerSource() {
    const suffix = currentQuality === 'standard' ? '' : `_${currentQuality}`;
    const path = `/output/${currentFilename.replace('.glb', '')}${suffix}.glb`;
    viewer.src = path;
    const label = formatLabel(currentFilename);
    viewerName.textContent = `${label} (${currentQuality.toUpperCase()})`;
}

const viewer = document.getElementById('viewer');
const emptyState = document.getElementById('empty-state');
const viewerFooter = document.getElementById('viewer-footer');
const viewerName = document.getElementById('viewer-name');
const listEl = document.getElementById('component-list');
const searchEl = document.getElementById('search');
const markerCard = document.getElementById('marker-card');
const markerCanvas = document.getElementById('marker-canvas');
const markerLabel = document.getElementById('marker-id-label');

async function loadModels() {
    try {
        let res = await fetch('/api/models');
        if (!res.ok) throw new Error();
        const data = await res.json();
        allModels = data.models.sort();
    } catch (e) {
        try {
            let res = await fetch('models.json');
            const data = await res.json();
            allModels = data.models.sort();
        } catch (err) {
            listEl.innerHTML = '<p class="muted">Error al cargar listado.</p>';
            return;
        }
    }
    renderList(allModels);
    if (allModels.length > 0) {
        selectModel(allModels[0], 0, listEl.querySelector('.comp-item'));
    }
}

function renderList(models) {
    listEl.innerHTML = '';
    models.forEach((filename, index) => {
        const item = document.createElement('div');
        item.className = 'comp-item';
        item.innerHTML = `<span class="comp-icon">${getIcon(filename)}</span><span>${formatLabel(filename)}</span>`;
        item.addEventListener('click', () => selectModel(filename, index, item));
        listEl.appendChild(item);
    });
}

function selectModel(filename, index, itemEl) {
    if (activeItem) activeItem.classList.remove('active');
    activeItem = itemEl;
    if (itemEl) itemEl.classList.add('active');

    viewer.style.opacity = '0';
    setTimeout(() => {
        currentFilename = filename;
        updateViewerSource();
        viewer.removeAttribute('hidden');
        emptyState.style.display = 'none';
        viewerFooter.removeAttribute('hidden');
        
        markerCard.removeAttribute('hidden');
        drawBarcode(markerCanvas, index, formatLabel(filename));
        markerLabel.textContent = `Barcode 3x3 ID: ${index}`;
        
        viewer.style.opacity = '1';
    }, 200);
}

/**
 * Dibuja el marcador con CONTRASTE MEJORADO y líneas más nítidas
 */
function drawBarcode(canvas, id, name) {
    const ctx = canvas.getContext('2d');
    const size = canvas.width;
    
    // Aumentamos ligeramente la zona segura blanca
    const margin = size * 0.20; 
    const innerSize = size - (2 * margin);
    const cellSize = innerSize / 5; // 1 borde + 3 datos + 1 borde

    // Fondo blanco puro
    ctx.fillStyle = '#FFFFFF';
    ctx.fillRect(0, 0, size, size);

    // Borde negro sólido (Thick)
    ctx.fillStyle = '#000000';
    ctx.fillRect(margin, margin, innerSize, innerSize);
    
    // Blanco interior para datos
    ctx.fillStyle = '#FFFFFF';
    ctx.fillRect(margin + cellSize, margin + cellSize, cellSize * 3, cellSize * 3);

    // Bits 3x3 con alta definición
    const binary = id.toString(2).padStart(9, '0');
    ctx.fillStyle = '#000000';
    for (let i = 0; i < 9; i++) {
        if (binary[i] === '1') {
            const row = Math.floor(i / 3);
            const col = i % 3;
            // Dibujamos con un pequeño offset para evitar hilos blancos
            ctx.fillRect(
                Math.floor(margin + (col + 1) * cellSize), 
                Math.floor(margin + (row + 1) * cellSize), 
                Math.ceil(cellSize), 
                Math.ceil(cellSize)
            );
        }
    }
}

searchEl.addEventListener('input', () => {
    const q = searchEl.value.toLowerCase();
    const filtered = allModels.filter(m => m.toLowerCase().includes(q));
    renderList(filtered);
});

loadModels();
