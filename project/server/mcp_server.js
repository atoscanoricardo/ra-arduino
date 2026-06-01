const { Server } = require("@modelcontextprotocol/sdk/server/index.js");
const { StdioServerTransport } = require("@modelcontextprotocol/sdk/server/stdio.js");
const { CallToolRequestSchema, ListToolsRequestSchema } = require("@modelcontextprotocol/sdk/types.js");
const { exec } = require("child_process");
const path = require("path");
const util = require("util");

const execPromise = util.promisify(exec);

// Definimos el servidor MCP
const server = new Server(
  { name: "blender-ar-generator", version: "1.0.0" },
  { capabilities: { tools: {} } }
);

// Definimos nuestra herramienta
server.setRequestHandler(ListToolsRequestSchema, async () => {
  return {
    tools: [
      {
        name: "generate_3d_component",
        description: "Generates an electronic 3D component using Blender and explicitly exports it to GLB format.",
        inputSchema: {
          type: "object",
          properties: {
            type: {
              type: "string",
              description: "The type of component to generate",
              enum: ["resistor", "capacitor", "water_molecule"]
            },
            value: {
              type: "string",
              description: "The technical value, e.g., '10k' for resistor or '100uf' for capacitor."
            }
          },
          required: ["type", "value"]
        }
      }
    ]
  };
});

// Manejador de la llamada a la herramienta
server.setRequestHandler(CallToolRequestSchema, async (request) => {
  if (request.params.name === "generate_3d_component") {
    const args = request.params.arguments || {};
    const type = args.type || "resistor";
    const value = args.value || "10k";

    try {
      const scriptPath = path.resolve(__dirname, "../blender/generator.py");

      // Construimos el comando usando la ruta absoluta típica en Mac para evitar problemas de PATH
      const blenderPath = "/Applications/Blender.app/Contents/MacOS/Blender";
      const cmd = `"${blenderPath}" -b -P "${scriptPath}" -- --type ${type} --value ${value}`;

      const { stdout, stderr } = await execPromise(cmd);

      return {
        content: [
          {
            type: "text",
            text: `Success! The 3D Component ${type}_${value}.glb has been generated in the /project/output/ folder.\nBlender Output:\n${stdout.slice(-300)}` // Slice to avoid overly long MCP responses
          }
        ]
      };

    } catch (err) {
      return {
        content: [
          {
            type: "text",
            text: `Error executing Blender.\nMake sure Blender is installed and in your PATH.\nDetails:\n${err.message}\nStdErr:\n${err.stderr}`
          }
        ],
        isError: true
      };
    }
  }

  throw new Error("Unknown tool");
});

// Usamos el transporte STDIO (Standard IO) requerido para los clientes como Cursor/Claude Desktop
async function main() {
  const transport = new StdioServerTransport();
  await server.connect(transport);
  console.error("Blender MCP Server running via STDIO");
}

main().catch(console.error);
