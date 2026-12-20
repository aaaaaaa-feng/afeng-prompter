// Local ASCII QR encoder for short LAN URLs. Version 3-L, one block, mask 0.
function drawCode(canvas, url) {
  const bytes = [...new TextEncoder().encode(url)]
  if (bytes.length > 53) throw Error('请直接打开下方地址')
  const bits = []
  function put(val, n) {
    for (let b=n-1; b>=0; b--) bits.push((val>>b)&1)
  }
  put(4,4)
  put(bytes.length,8)
  bytes.forEach(x=>put(x,8))
  put(0,4)
  const data=[]
  for (let i=0;i<bits.length;i+=8) data.push(bits.slice(i,i+8).reduce((v,b)=>v*2+b,0))
  for (let pad=0;data.length<55;pad++) data.push(pad%2?17:236)
  function mul(x,y) {
    let v=0
    while(y) {
      if(y&1) v^=x
      y>>=1
      x=(x<<1)^((x&128)?0x11d:0)
    }
    return v
  }
  let gen=[1]
  for(let j=0,alpha=1;j<15;j++,alpha=mul(alpha,2)){
    let g=[...gen,0]
    gen.forEach((v,k)=>g[k+1]^=mul(v,alpha))
    gen=g
  }
  const remainder=data.concat(Array(15).fill(0))
  for(let i=0;i<data.length;i++){
    const t=remainder[i]
    gen.forEach((v,j)=>remainder[i+j]^=mul(v,t))
  }
  bits.length=0
  data.concat(remainder.slice(-15)).forEach(x=>put(x,8))
  const n=29, map=Array.from({length:n},()=>Array(n).fill(-1))
  for(let j=0;j<n;j++) map[6][j]=map[j][6]=1-j%2
  function target(x,y,r) {
    for(let i=-r;i<=r;i++) for(let j=-r;j<=r;j++){
      const a=x+j,b=y+i,d=Math.max(Math.abs(i),Math.abs(j))
      if(a>=0&&a<n&&b>=0&&b<n) map[b][a]=+(r===4?d!==2&&d!==4:d!==1)
    }
  }
  target(3,3,4); target(n-4,3,4); target(3,n-4,4); target(22,22,2)
  const fmt=i=>(0x77c4>>i)&1
  for(let i=0;i<15;i++){
    if(i<8) {
      map[i<6?i:i+1][8]=fmt(i)
      map[8][n-1-i]=fmt(i)
    } else {
      map[8][i===8?7:14-i]=fmt(i)
      map[n-15+i][8]=fmt(i)
    }
  }
  map[n-8][8]=1
  let k=0,up=true
  for(let x=n-1;x>0;x-=2){
    if(x===6) x--
    for(let j=0;j<n;j++){
      const y=up?n-1-j:j
      for(let a=x;a>=x-1;a--) if(map[y][a]===-1)
        map[y][a]=(bits[k++]||0)^+((a+y)%2===0)
    }
    up=!up
  }
  const ctx=canvas.getContext('2d')
  canvas.width=canvas.height=(n+8)*8
  ctx.fillStyle='#fff'; ctx.fillRect(0,0,canvas.width,canvas.height)
  ctx.fillStyle='#000'
  map.forEach((row,y)=>row.forEach((b,x)=>{if(b)ctx.fillRect((x+4)*8,(y+4)*8,8,8)}))
}
