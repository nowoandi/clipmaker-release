// Сцена для scripts/light_fx.py: ночное небо, лампы, светлый диск (луна), вода.
// Копируется в проект рядом с планом и правится под ролик; числа ролика лежат в плане (поле data), не здесь.
//
// Что умеет (каждая часть молчит, пока в плане нет её данных):
//   звёзды за людьми и листвой            — всегда; привязаны к диску (disc.seeds в плане) или стоят на месте
//   свет ламп на каждый удар бочки        — всегда
//   диск дышит на удары и разгорается     — data.swell: [начало, пик, спад с, спад до] в секундах
//   блики на воде под диском              — data.horizon: по числу на план (в радиусах диска ниже его центра)
//   вспышка и искры на летящей точке      — data.flare: {t, shot, t0, t1, x: [a,b,c], y: [a,b,c]} (путь a + b·t + c·t²)
//   звёзды разгораются по одной на удар   — data.nodes: {kicks: [...], fade: [с, до], at: [[x, y], ...]} до 7 точек, в радиусах диска
//   две звезды сходятся в одну            — data.pair: {shot, on: [с, до], move: [с, до], merge, a, b, m} в радиусах диска
//   мягкость там, где фон не в фокусе     — data.soft: по числу 0..1 на план
//
// Откуда правила (слепой критик, 27.11.2026): линии между звёздами читаются как инфографика, лучи от диска
// делают из него прожектор, резкий крестик на размытом небе выдаёт вставку. Поэтому линий и лучей здесь нет.
const pad = (list, n, fill) => list.concat(Array(Math.max(0, n - list.length)).fill(fill)).slice(0, n);

const SCENE = {
  // Источники света кадра (для размытого свечения) и ключ: синее = небо или вода, туда можно класть свет «за людьми».
  source: `
uniform vec3 uDisc, uMx, uMy;
uniform float uTrail, uHor;
vec4 source(vec3 c, vec2 p){
  float l = dot(c, LUM), rb = c.r - c.b;
  float key = clamp((c.b-c.r-0.07)/0.11, 0.0, 1.0) * clamp((c.b-c.g-0.02)/0.06, 0.0, 1.0);
  // лампа: либо почти белое ядро, либо яркое оранжевое свечение; кремовая ткань и кожа сюда не попадают
  float e = max(smoothstep(0.90,0.97,l), smoothstep(0.70,0.80,l)*smoothstep(0.27,0.36,rb));
  if (uDisc.z > 0.0) e *= smoothstep(1.08, 1.25, length(p - uDisc.xy)/uDisc.z);                  // диск не лампа
  if (uTrail > 0.0){                                                                            // летящая точка из монтажа тоже
    vec2 h = vec2(uMx.x + uMx.y*uT + uMx.z*uT*uT, uMy.x + uMy.y*uT + uMy.z*uT*uT);
    vec2 v = normalize(vec2(uMx.y + 2.0*uMx.z*uT, uMy.y + 2.0*uMy.z*uT)), d = p - h;
    if (dot(d, v) < 40.0) e *= smoothstep(18.0, 40.0, abs(d.x*v.y - d.y*v.x));
  }
  if (p.y > uHor){ vec3 avg = frameAt(p, 5.0); e *= 1.0 - smoothstep(0.02, 0.10, avg.b - avg.r); }   // блики на воде тоже
  return vec4(c*e, key);
}`,

  light: `
uniform vec3 uDisc, uAnchor, uMx, uMy;
uniform vec2 uDust, uPA, uPB;
uniform float uSwell, uHor, uSoft, uPair, uMerge, uFlare;
uniform float uNode[7];
uniform vec2 uNodeAt[7];

// Звёзды заданы в радиусах диска от его центра: небо одно во всех планах и едет вместе с диском.
vec3 stars(vec2 p){
  vec2 q = (p - uAnchor.xy)/uAnchor.z;
  const float G = 2.3;
  vec2 id = floor(q*G);
  vec3 c = vec3(0.0);
  for (int j=-1;j<=1;j++) for (int i=-1;i<=1;i++){
    vec2 cid = id + vec2(float(i), float(j));
    if (h21(cid) > 0.62) continue;
    vec2 d = (q - (cid + 0.12 + 0.76*vec2(h21(cid+7.1), h21(cid+13.7)))/G)*uAnchor.z;
    float mag = pow(h21(cid+3.3), 6.0);                                   // ярких мало, тусклых много
    float tw = 0.70 + 0.30*sin(uT*(2.5+6.0*h21(cid+5.5)) + 6.2832*h21(cid+9.9));
    float s = (1.0 + 0.8*mag)*(1.0 + 1.1*uSoft);
    float core = exp(-dot(d,d)/(2.0*s*s))*(0.16 + 1.15*mag)/(1.0 + 0.9*uSoft);
    float halo = mag*0.10*exp(-length(d)/5.0) + 0.22*glint(d, 5.0+9.0*mag, uSoft)*smoothstep(0.6,0.9,mag);
    c += mix(vec3(0.74,0.85,1.0), vec3(1.0,0.90,0.76), h21(cid+21.0))*(core + halo)*tw;
  }
  return c;
}

// Отдельные звёзды, которые разгораются по очереди (uNode — сила каждой, 0..1).
vec3 nodes(vec2 p){
  vec2 q = (p - uAnchor.xy)/uAnchor.z;
  vec3 c = vec3(0.0);
  for (int j=0;j<7;j++){
    vec2 d = (q - uNodeAt[j])*uAnchor.z;
    if (dot(d,d) > 6400.0) continue;
    float f = uNode[j];
    c += vec3(0.86,0.92,1.0)*(exp(-dot(d,d)/(2.0*1.6*1.6))*(0.55 + 0.9*f) + (0.05 + 0.16*f)*exp(-length(d)/7.0)
                              + (0.08 + 0.42*f)*glint(d, 8.0 + 22.0*f, uSoft));
  }
  return c;
}

// Искры за летящей точкой: рождаются там, где она прошла, и медленно оседают.
vec2 headAt(float t){ return vec2(uMx.x + uMx.y*t + uMx.z*t*t, uMy.x + uMy.y*t + uMy.z*t*t); }
vec3 dust(vec2 p){
  if (uT < uDust.x || uT > uDust.y + 2.0) return vec3(0.0);
  vec3 c = vec3(0.0);
  for (int i=0;i<90;i++){
    float fi = float(i);
    float born = mix(uDust.x, uDust.y, (fi + h21(vec2(fi,1.7)))/90.0), age = uT - born;
    float life = 0.7 + 1.1*h21(vec2(fi,3.1));
    if (age < 0.0 || age > life) continue;
    vec2 v = vec2(-34.0, 28.0) + (vec2(h21(vec2(fi,5.3)), h21(vec2(fi,7.9))) - 0.5)*vec2(60.0, 50.0);
    vec2 d = p - (headAt(born) + v*(1.0-exp(-age*2.5))/2.5 + vec2(0.0, 26.0*age*age));
    float k = 1.0 - age/life, s = 1.0 + 1.3*h21(vec2(fi,11.3));
    float tw = 0.55 + 0.45*sin(uT*(18.0+14.0*h21(vec2(fi,9.1))) + fi);
    c += mix(vec3(1.0,0.82,0.55), vec3(0.9,0.95,1.0), h21(vec2(fi,13.7)))*exp(-dot(d,d)/(2.0*s*s))*k*k*tw*1.3;
  }
  return c;
}

// Диск дышит на удары и мягко разгорается. Лучей нет: с ними луна читалась как прожектор.
float discGlow(float outside){
  return exp(-outside/0.45)*(0.10*uPulse + 0.30*uSwell) + exp(-outside/1.6)*(0.03*uPulse + 0.11*uSwell);
}

// Блики на воде: загораются на синей воде рядом со светлой дорожкой, чаще на тарелках.
vec3 glitter(vec2 p){
  float below = smoothstep(uHor + 2.0, uHor + 14.0, p.y);
  if (below <= 0.0) return vec3(0.0);
  float path = smoothstep(0.26, 0.50, dot(frameAt(p, 4.5), LUM));                            // рядом светло = дорожка
  path *= exp(-pow((p.x - uAnchor.x)/(2.8*uAnchor.z), 2.0));                                 // дорожка лежит под диском
  if (path <= 0.0) return vec3(0.0);
  float cs = mix(7.0, 16.0, uSoft), s = mix(1.2, 4.5, uSoft), c = 0.0;
  vec2 id = floor(p/cs);
  for (int j=-1;j<=1;j++) for (int i=-1;i<=1;i++){
    vec2 cid = id + vec2(float(i), float(j));
    float ph = uT*5.0 + h21(cid)*7.0, k = floor(ph);
    if (h21(cid + k*0.37) < 0.80) continue;                                                // каждая пятая клетка
    vec2 d = (p - (cid + 0.2 + 0.6*vec2(h21(cid+k*1.3+2.0), h21(cid+k*2.1+5.0)))*cs)*vec2(0.6, 1.0);
    c += exp(-dot(d,d)/(2.0*s*s))*pow(sin(3.14159*fract(ph)), 2.0);
  }
  return vec3(1.0,0.93,0.80)*c*path*below*(0.45 + 1.4*uHigh + 0.5*uPulse)*mix(1.0, 0.55, uSoft);
}

// Две звезды идут навстречу и становятся одной.
vec3 pairFx(vec2 p){
  vec3 c = vec3(0.0);
  if (uPair > 0.0) for (int i=0;i<2;i++){
    vec2 d = p - (uAnchor.xy + (i==0 ? uPA : uPB)*uAnchor.z);
    vec3 col = i==0 ? vec3(1.0,0.78,0.55) : vec3(0.70,0.86,1.0);
    float s = 2.2*(1.0 + 1.1*uSoft);
    c += col*(exp(-dot(d,d)/(2.0*s*s))*1.5/(1.0 + 0.9*uSoft) + 0.22*exp(-length(d)/9.0) + 0.35*glint(d, 13.0, uSoft))*uPair;
  }
  if (uMerge > 0.0){
    vec2 d = p - (uAnchor.xy + 0.5*(uPA+uPB)*uAnchor.z);
    float s = 3.4*(1.0 + 1.1*uSoft);
    c += vec3(1.0,0.93,0.80)*(exp(-dot(d,d)/(2.0*s*s))*1.8/(1.0 + 0.6*uSoft) + 0.5*exp(-length(d)/20.0)
                              + 0.6*glint(d, 34.0 - 14.0*uSoft, uSoft))*uMerge;
  }
  return c;
}

vec3 light(vec2 p, vec3 base){
  float key = keyTight(p);
  float sky = 1.0 - smoothstep(uHor - 240.0, uHor - 14.0, p.y);                 // к горизонту звёзды гаснут
  vec3 fx = vec3(0.0);
  vec3 soft = frameAt(p, 1.5);
  float clear = smoothstep(0.74, 0.86, 1.0 - soft.r/max(soft.b, 0.02));         // за облаками и в дымке небо серее: там звёзд нет
  float ml = uDisc.z > 0.0 ? length(p - uDisc.xy)/uDisc.z : 1e3;
  if (key > 0.0){
    float far = smoothstep(1.25, 2.6, ml);                                      // рядом с диском звёзд не видно
    fx += ((stars(p)*far*(0.80 + 0.55*uHigh) + nodes(p))*sky*clear + dust(p) + glitter(p) + pairFx(p))*key;
  }
  if (uDisc.z > 0.0){
    // Ореол: на небе и на светлой кайме у диска (там в кадре бывает тёплый блик, по цвету это не небо); на сам диск не заходит.
    float own = keyAt(p), near = keyBlur(p, 3.5), edge = smoothstep(0.985, 1.0, ml);
    float rim = (1.0 - smoothstep(1.25, 1.45, ml))*(1.0 - smoothstep(-0.45, -0.15, (p.y - uDisc.y)/uDisc.z));
    fx += vec3(0.80,0.88,1.0)*discGlow(max(ml - 1.0, 0.0))*max(max(own, rim), smoothstep(0.12, 0.55, near))*edge;
    // контровой свет: кромка волос и плеч рядом с небом у диска чуть светлеет, когда он разгорается
    fx += vec3(0.80,0.88,1.0)*clamp(near - own, 0.0, 1.0)*exp(-max(ml - 1.0, 0.0)/1.2)*(0.45*uSwell + 0.10*uPulse)*edge;
  }
  if (uFlare > 0.0){ vec2 d = p - headAt(uT); fx += vec3(1.0,0.98,0.95)*(0.9*exp(-length(d)/14.0) + 0.7*glint(d, 26.0, 0.0))*uFlare; }
  fx += bloom(p)*vec3(1.0,0.80,0.52)*uPulse*3.3;                                // лампы расплываются на удар
  return fx;
}`,

  uniforms(f) {
    const D = f.data, disc = f.track.disc && f.track.disc[f.i];
    const hz = D.horizon ? D.horizon[f.shot] : null;
    const u = {
      uDisc: disc || [0, 0, 0],
      uAnchor: disc || [CTX.w / 2, 0, 100],            // без диска небо стоит на месте, мера — 100 пикселей
      uHor: hz == null ? 1e9 : (disc ? disc[1] + hz * disc[2] : hz),
      uSoft: D.soft ? D.soft[f.shot] : 0,
      uSwell: D.swell ? ss(D.swell[0], D.swell[1], f.t) * (1 - ss(D.swell[2], D.swell[3], f.t)) : 0,
    };
    const fl = D.flare, on = !!fl && f.shot === fl.shot;
    u.uMx = fl ? fl.x : [0, 0, 0];
    u.uMy = fl ? fl.y : [0, 0, 0];
    u.uTrail = on && f.t > fl.t0 - 0.1 ? 1 : 0;
    u.uDust = [on ? fl.t0 : 1e9, fl ? fl.t1 : 0];
    u.uFlare = on && f.t <= fl.t1
      ? ss(fl.t - 0.06, fl.t + 0.02, f.t) * Math.exp(-Math.max(f.t - fl.t - 0.02, 0) * 3.2) * (1 - ss(fl.t1 - 0.25, fl.t1, f.t)) : 0;
    const nd = D.nodes;
    u.uNodeAt = v2(pad(nd ? nd.at : [], 7, [1e4, 1e4]));
    u.uNode = v1(pad(nd ? nd.kicks.map((k) => f.t < k - 0.02 ? 0
      : ss(k - 0.02, k + 0.05, f.t) * (0.3 + 0.7 * Math.exp(-Math.max(f.t - k, 0) * 2.4)) * (1 - ss(nd.fade[0], nd.fade[1], f.t))) : [], 7, 0));
    const pr = D.pair, here = !!pr && f.shot === pr.shot, m = pr ? ss(pr.move[0], pr.move[1], f.t) : 0;
    u.uPA = pr ? mix2(pr.a, pr.m, m) : [0, 0];
    u.uPB = pr ? mix2(pr.b, pr.m, m) : [0, 0];
    u.uPair = here ? ss(pr.on[0], pr.on[1], f.t) * (1 - ss(pr.merge - 0.05, pr.merge + 0.12, f.t)) : 0;
    u.uMerge = !here || f.t < pr.merge - 0.05 ? 0
      : ss(pr.merge - 0.05, pr.merge + 0.04, f.t) * (0.35 + 0.65 * Math.exp(-Math.max(f.t - pr.merge, 0) * 2.0));
    return u;
  },
};
