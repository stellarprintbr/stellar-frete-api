"""
Visualização 3D do resultado real do motor.

Diferença importante em relação aos exemplos didáticos anteriores: aqui as
posições e dimensões vêm DIRETO da resposta do `resolver()` — não são
ilustrativas. Se o algoritmo mudar de ideia sobre onde um item vai, o desenho
muda junto, porque os dois usam a mesma fonte de verdade.

Gera uma página HTML autocontida (Three.js via CDN), sem dependência de banco
nem de front-end externo. Serve tanto pra conferência do expedidor quanto pra
depurar visualmente por que o motor escolheu um layout específico.
"""
from __future__ import annotations

import json

# Paleta estável por SKU: mesmo SKU sempre a mesma cor, mesmo entre chamadas
# diferentes — importante pra quem compara duas cotações lado a lado.
_PALETA = [
    "0x8fa6c9", "0xc9a876", "0xc9615a", "0xa8c98f", "0xd99b6a",
    "0x9e8fc9", "0x6fb0a8", "0xc98fb0", "0xb0c98f", "0x8fc9c2",
]


def _cor_para_sku(sku: str) -> str:
    indice = sum(ord(c) for c in sku) % len(_PALETA)
    return _PALETA[indice]


def gerar_html(resposta: dict, titulo: str = "Layout do pedido") -> str:
    """`resposta` é o dict já serializado pelo endpoint /v1/embalar
    (mesmo formato documentado no guia). Devolve HTML completo, pronto pra
    servir com media_type='text/html'."""

    volumes = resposta.get("volumes", [])
    skus = sorted({item["sku"] for v in volumes for item in v["itens"]})
    legenda = {sku: _cor_para_sku(sku) for sku in skus}

    cenas_js = []
    blocos_html = []

    for v in volumes:
        holder_id = f"caixa-{v['sequencia']}"
        comp_mm, larg_mm, alt_mm = (
            int(round(v["dimensoes_externas_cm"][0] * 10)),
            int(round(v["dimensoes_externas_cm"][1] * 10)),
            int(round(v["dimensoes_externas_cm"][2] * 10)),
        )
        itens_js = []
        for it in v["itens"]:
            x, y, z = it["posicao_mm"]
            dx, dy, dz = it["dimensoes_ocupadas_mm"]
            itens_js.append({
                "sku": it["sku"], "cor": _cor_para_sku(it["sku"]),
                "pos": [x, y, z], "dims": [dx, dy, dz],
            })

        cx_nome = v["caixa"]["nome"] if v["caixa"] else "Sem caixa"
        cx_cod = v["caixa"]["codigo"] if v["caixa"] else "-"

        cenas_js.append(
            f"buildScene('{holder_id}', [{comp_mm},{larg_mm},{alt_mm}], "
            f"{json.dumps(itens_js)});"
        )

        ocup = v.get("ocupacao_percentual")
        blocos_html.append(f"""
  <div class="viewer">
    <div class="viewer-head">
      <div class="viewer-title">Volume {v['sequencia']} — {cx_nome} ({cx_cod})</div>
      <div class="viewer-meta">
        cubado {v['peso_cubado_kg']}kg · real {v['peso_real_kg']}kg
        {f'· ocupação {ocup}%' if ocup is not None else ''}
      </div>
    </div>
    <div id="{holder_id}" class="canvas-3d"></div>
  </div>""")

    legenda_html = "".join(
        f'<div class="legend-item"><span class="swatch" '
        f'style="background:#{cor[2:]}"></span>{sku}</div>'
        for sku, cor in legenda.items()
    )

    resumo = resposta.get("resumo") or {}
    resumo_html = ""
    if resumo:
        custo_reais = resumo.get("custo_estimado_centavos", 0) / 100
        resumo_html = f"""
  <div class="resumo">
    <div><span class="n">{resumo.get('total_volumes', '-')}</span><span class="l">volumes</span></div>
    <div><span class="n">{resumo.get('peso_taxavel_total_kg', '-')}</span><span class="l">kg taxável</span></div>
    <div><span class="n">R$ {custo_reais:.2f}</span><span class="l">custo estimado</span></div>
  </div>"""

    alertas_html = ""
    alertas = resposta.get("alertas") or []
    if alertas:
        itens_alerta = "".join(f"<li><code>{a['codigo']}</code> — {a['mensagem']}</li>" for a in alertas)
        alertas_html = f'<div class="alertas"><strong>Alertas:</strong><ul>{itens_alerta}</ul></div>'

    return f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{titulo}</title>
<script src="https://cdnjs.cloudflare.com/ajax/libs/three.js/r128/three.min.js"></script>
<style>
  :root{{--ink:#1c1a17;--paper:#eeece4;--panel:#fff;--line:#d8d4c8;--accent:#b5482f;}}
  *{{box-sizing:border-box;}}
  body{{margin:0;background:var(--paper);color:var(--ink);
       font-family:Georgia,'Iowan Old Style',serif;-webkit-font-smoothing:antialiased;}}
  .wrap{{max-width:1040px;margin:0 auto;padding:32px 22px 70px;}}
  h1{{font-size:26px;margin:0 0 4px;}}
  .sub{{font-size:13.5px;color:#5a564d;font-family:'JetBrains Mono',monospace;}}
  .resumo{{display:flex;gap:12px;margin:18px 0;flex-wrap:wrap;}}
  .resumo div{{background:var(--panel);border:1px solid var(--line);border-radius:5px;
    padding:10px 16px;font-family:'JetBrains Mono',monospace;}}
  .resumo .n{{display:block;font-size:18px;font-weight:700;color:var(--accent);}}
  .resumo .l{{font-size:10px;text-transform:uppercase;letter-spacing:.05em;color:#8a8577;}}
  .alertas{{background:#fdf4e0;border-left:3px solid #b5482f;padding:10px 16px;
    font-size:13px;margin:14px 0;border-radius:4px;}}
  .alertas ul{{margin:6px 0 0;padding-left:18px;}}
  .viewer{{background:var(--panel);border:1px solid var(--line);border-radius:6px;
    margin:18px 0;overflow:hidden;}}
  .viewer-head{{display:flex;justify-content:space-between;align-items:center;
    padding:10px 16px;border-bottom:1px solid var(--line);background:#f8f7f2;
    flex-wrap:wrap;gap:6px;}}
  .viewer-title{{font-family:'JetBrains Mono',monospace;font-size:12px;
    text-transform:uppercase;letter-spacing:.04em;color:#6b6558;}}
  .viewer-meta{{font-family:'JetBrains Mono',monospace;font-size:11.5px;color:#8a8577;}}
  .canvas-3d{{width:100%;height:340px;background:linear-gradient(180deg,#fbfaf6,#f0eee6);
    touch-action:none;}}
  .legend{{display:flex;flex-wrap:wrap;gap:12px;margin:14px 0;font-family:'JetBrains Mono',monospace;
    font-size:11.5px;}}
  .legend-item{{display:flex;align-items:center;gap:6px;color:#4a463c;}}
  .swatch{{width:11px;height:11px;border-radius:2px;flex-shrink:0;}}
  .hint{{font-family:'JetBrains Mono',monospace;font-size:10.5px;color:#9a9587;
    text-align:center;margin-top:6px;}}
</style>
</head>
<body>
<div class="wrap">
  <h1>{titulo}</h1>
  <div class="sub">Layout calculado pelo motor — coordenadas reais, não ilustrativas.</div>
  {resumo_html}
  {alertas_html}
  <div class="legend">{legenda_html}</div>
  {"".join(blocos_html) if blocos_html else "<p>Nenhum volume pra exibir.</p>"}
  <div class="hint">clique e arraste pra girar · scroll pra zoom</div>
</div>
<script>
function buildScene(holderId, boxDims, items) {{
  const holder = document.getElementById(holderId);
  const w = holder.clientWidth, h = holder.clientHeight;
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(45, w/h, 0.1, 5000);
  const renderer = new THREE.WebGLRenderer({{antialias:true, alpha:true}});
  renderer.setSize(w, h);
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  holder.appendChild(renderer.domElement);

  scene.add(new THREE.AmbientLight(0xffffff, 0.75));
  const dir = new THREE.DirectionalLight(0xffffff, 0.6);
  dir.position.set(80,120,100); scene.add(dir);
  const dir2 = new THREE.DirectionalLight(0xffffff, 0.3);
  dir2.position.set(-80,40,-60); scene.add(dir2);

  const group = new THREE.Group();
  scene.add(group);

  const [C,L,A] = boxDims;
  const boxGeo = new THREE.BoxGeometry(C, A, L);
  const boxLines = new THREE.LineSegments(new THREE.EdgesGeometry(boxGeo),
    new THREE.LineBasicMaterial({{color:0x1c1a17}}));
  boxLines.position.set(C/2, A/2, L/2);
  group.add(boxLines);
  const boxMesh = new THREE.Mesh(boxGeo,
    new THREE.MeshStandardMaterial({{color:0x8fa6c9, transparent:true, opacity:0.04, side:THREE.DoubleSide}}));
  boxMesh.position.set(C/2, A/2, L/2);
  group.add(boxMesh);

  const grid = new THREE.GridHelper(Math.max(C,L)*1.3, 10, 0xd8d4c8, 0xe8e5db);
  grid.position.set(C/2, -0.5, L/2);
  group.add(grid);

  // itens: posicao_mm e dimensoes_ocupadas_mm vêm em X=comprimento, Y=largura, Z=altura
  // Three.js usa Y como "pra cima" -> mapeamos Z(altura) -> Y(three), Y(largura) -> Z(three)
  items.forEach(it => {{
    const [x,y,z] = it.pos;
    const [dx,dy,dz] = it.dims;
    const geo = new THREE.BoxGeometry(dx, dz, dy);
    const mat = new THREE.MeshStandardMaterial({{color: parseInt(it.cor), roughness:0.6, metalness:0.05}});
    const mesh = new THREE.Mesh(geo, mat);
    mesh.position.set(x + dx/2, z + dz/2, y + dy/2);
    group.add(mesh);
    const edges = new THREE.LineSegments(new THREE.EdgesGeometry(geo),
      new THREE.LineBasicMaterial({{color:0x1c1a17, transparent:true, opacity:0.35}}));
    edges.position.copy(mesh.position);
    group.add(edges);
  }});

  const maxDim = Math.max(C,L,A);
  let theta = Math.PI*0.28, phi = Math.PI*0.38, radius = maxDim*1.6;
  const center = new THREE.Vector3(C/2, A/3, L/2);
  function updateCam(){{
    camera.position.set(
      center.x + radius*Math.sin(phi)*Math.sin(theta),
      center.y + radius*Math.cos(phi),
      center.z + radius*Math.sin(phi)*Math.cos(theta)
    );
    camera.lookAt(center);
  }}
  updateCam();

  let dragging=false, px=0, py=0, autoRotate=true;
  renderer.domElement.addEventListener('pointerdown', e=>{{dragging=true;px=e.clientX;py=e.clientY;autoRotate=false;}});
  window.addEventListener('pointerup', ()=>dragging=false);
  window.addEventListener('pointermove', e=>{{
    if(!dragging) return;
    theta -= (e.clientX-px)*0.006; phi -= (e.clientY-py)*0.006;
    phi = Math.max(0.15, Math.min(Math.PI-0.15, phi));
    px=e.clientX; py=e.clientY; updateCam();
  }});
  renderer.domElement.addEventListener('wheel', e=>{{
    e.preventDefault(); radius *= (1+e.deltaY*0.001);
    radius = Math.max(maxDim*0.5, Math.min(maxDim*4, radius)); updateCam();
  }}, {{passive:false}});

  (function animate(){{
    requestAnimationFrame(animate);
    if(autoRotate){{theta += 0.0025; updateCam();}}
    renderer.render(scene, camera);
  }})();

  window.addEventListener('resize', ()=>{{
    const nw = holder.clientWidth, nh = holder.clientHeight;
    camera.aspect = nw/nh; camera.updateProjectionMatrix(); renderer.setSize(nw, nh);
  }});
}}
{"".join(cenas_js)}
</script>
</body>
</html>"""
