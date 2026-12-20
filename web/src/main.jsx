import AccountHistory from './AccountHistory'
import React, {useEffect, useRef, useState} from 'react'
import {createRoot} from 'react-dom/client'
import {Field,FieldLabel} from '@ui-sdk/react/field'
import {GlassButton, GlassActionButton, GlassButtonGroup, GlassButtonGroupItem, GlassButtonGroupSeparator, GlassTabs} from '@/components/liquid-glass'
import {GlassInput} from '@/components/liquid-glass/glass-input'
import {GlassDialog, GlassDialogContent, GlassDialogTitle, GlassDialogDescription, GlassDialogFooter, GlassDialogClose, createConfirm} from '@/components/liquid-glass/glass-dialog'
import {Monitor, Sun, Moon, ScanLine, Settings2, UsersRound, Play, Pause, Square, Copy, Maximize2, Minimize2, ChevronRight, ChevronLeft, Terminal, FolderOpen, Target, RotateCw, Laptop, LogOut, Hash} from 'lucide-react'
import '@fontsource-variable/inter'
import './style.css'
import lake from './lake.png'

const pages = [
  {value:'monitor', label:'Theo dõi', icon:<Monitor/>},
  {value:'settings', label:'Cấu hình', icon:<Settings2/>},
  {value:'accounts', label:'Tài khoản', icon:<UsersRound/>},
]
const modes = [['dark','Tối',Moon],['light','Sáng',Sun],['system','Hệ thống',Laptop]]
const accent='bg-[#ffdbad] text-[#282019]'
const panelButton='bg-[#e7f0f5] text-[#183344] dark:bg-[#334853] dark:text-white'
const stamp=()=>new Date().toTimeString().slice(0,8)
const pad=n=>String(n).padStart(2,'0')
const bridge=new Promise(resolve=>new QWebChannel(window.qt.webChannelTransport, channel=>resolve(channel.objects.bot)))
async function rpc(op,data={}){
  const api=await bridge
  const raw=await new Promise(resolve=>api.request(JSON.stringify({op,...data}),resolve))
  const result=JSON.parse(raw)
  if(result.error) throw new Error(result.error)
  return result.value
}
function mark(){
  return <svg width="32" height="36" viewBox="0 0 32 36" fill="none" aria-hidden="true">
    <path d="M16 1 30 17 16 34 2 17Z" stroke="#ffe1b9" strokeWidth="1.8" strokeLinejoin="round"/>
    <path d="M16 1 10 17 16 34 22 17Z" fill="#ffe1b9"/><path d="M2 17h28" stroke="#ffe1b9" strokeWidth="1.5"/>
  </svg>
}
function TextField({name,title,value,onChange,type='text',...props}){
  return <Field name={name} className="field">
    <FieldLabel>{title}</FieldLabel>
    <GlassInput className="w-full" value={value} type={type} onValueChange={onChange} autoComplete="off"
      clearable={false} clearLabel="Xóa" {...props}/>
  </Field>
}
function IconAction({title,children,...props}){
  return <GlassButtonGroupItem aria-label={title} title={title} {...props}>{children}</GlassButtonGroupItem>
}
const LogPane=React.memo(function LogPane({device, number, data, focus, toggle, notify, paused, stopping, scanning, start, manage, editLimit}){
  const log=useRef(null), follow=useRef(true)
  useEffect(()=>{
    if(follow.current)log.current.scrollTop=log.current.scrollHeight
  },[data.lines])
  async function copy(){
    try{
      await rpc('copy',{text:data.lines.map(l=>l.time+'  '+l.text).join('\n')})
      notify('Đã sao chép nhật ký Máy '+pad(number)+'.')
    }catch(e){notify(e.message)}
  }
  const stoppingDevice=['Dừng để đăng xuất','Đang dừng'].includes(data.status)
  const status=data.active&&stopping?'Đang dừng':data.active&&(paused||data.paused)&&!stoppingDevice?'Tạm dừng':data.status
  const tone={'Đang chạy':'active',done:'active','Đã đăng xuất':'active','Lỗi':'error','Tạm dừng':'waiting','Chờ đăng nhập':'waiting','Chờ đăng xuất':'waiting','Đang đăng xuất':'waiting','Chưa xác nhận đăng xuất':'waiting'}[status]||''
  const blocked=scanning||paused||stopping||data.paused
  const login=data.gate&&data.status==='Chờ đăng nhập'
  async function acknowledge(){
    try{await rpc('ack',{device,gate:data.gate})}catch(e){notify(e.message)}
  }
  return <section className="device" aria-label={'Máy '+number}>
    <div className="deviceHead">
      <div className="machine"><span className="machineIcon"><Terminal size={18}/></span>
      <div><h2>Máy {pad(number)}</h2><code>{device}</code></div></div>
      <GlassButtonGroup aria-label={'Công cụ máy '+number} material="tinted" className={panelButton} size="sm">
        <IconAction title={'Đặt số trận Máy '+pad(number)} disabled={scanning||stopping||stoppingDevice||['Đang đăng xuất','Chờ đăng xuất'].includes(data.status)}
          onClick={()=>editLimit(device)}><Hash className={data.nextLimit||data.manual?'manualIcon':''}/></IconAction>
        <GlassButtonGroupSeparator/>
        <IconAction title="Sao chép nhật ký" disabled={!data.lines.length} onClick={copy}><Copy/></IconAction>
        <GlassButtonGroupSeparator/>
        <IconAction title={focus?'Thu nhỏ':'Phóng to'} onClick={toggle}>{focus?<Minimize2/>:<Maximize2/>}</IconAction>
      </GlassButtonGroup>
    </div>
    {(data.name||data.gate)&&<div className="assignment">
      <span title={data.name}>{data.total?data.number+'/'+data.total+' · ':null}<b>{data.name}</b></span>
      {data.gate&&<GlassButton size="sm" material="tinted" className={accent} disabled={blocked}
        onClick={acknowledge}>{login?'Đúng tài khoản':'Đã đăng xuất'}</GlassButton>}
    </div>}
    <div className="progress"><span className={'status '+tone}><i/>{status}</span>
      {data.nextLimit?<span className="manualIcon">Lượt tới · {data.nextLimit} trận</span>:
        <span>{data.manual&&<span className="manualIcon">Thủ công · </span>}{data.pendingLimit?(data.games?'Đã chơi '+data.games+' trận':'Tự động'):data.limit===0?'Đã đủ 20/20':<><b>{data.games}</b> / {data.limit} trận</>}</span>}
    </div>
    <div className="rail"><div style={{width:data.pendingLimit||data.nextLimit?'0%':data.limit===0?'100%':100*data.games/data.limit+'%'}}/></div>
    <div className="console" ref={log} role="log" tabIndex={0} onScroll={e=>{
      const el=e.currentTarget; follow.current=el.scrollHeight-el.clientHeight-el.scrollTop<16
    }}>
      {!data.lines.length&&<div className="quiet">Chờ bắt đầu phiên chạy<span className="caret"/></div>}
      {data.lines.map(line=><div key={line.id} className="entry"><time>{line.time}</time>
        <span className={/^(Đã|done)/.test(line.text)?'success':/^Lỗi/.test(line.text)?'error':/^(Chưa|Chờ|Tạm|Không)/.test(line.text)?'waiting':''}>{line.text}</span>
      </div>)}
    </div>
    <div className="deviceActions" role="group" aria-label={'Điều khiển Máy '+pad(number)}>
      {data.active?
        <button className="runOne pauseOne" disabled={paused||stopping||stoppingDevice||(data.status==='Đang đăng xuất'&&!data.paused)}
          aria-label={(data.paused?'Tiếp tục':'Tạm dừng')+' Máy '+pad(number)} onClick={()=>manage('pause_device',device)}>
          {data.paused?<><Play/>Tiếp tục</>:<><Pause/>Tạm dừng</>}
        </button>:
        <button className="runOne" disabled={blocked} onClick={()=>start(device)}><Play/>Bắt đầu</button>}
      <button className="endOne" disabled={!data.active||stopping||data.status==='Đang dừng'} onClick={()=>manage('stop',device)}><Square/>Kết thúc</button>
      <button className="logoutOne" disabled={blocked||['Đang đăng xuất','Dừng để đăng xuất','Đang dừng'].includes(data.status)} onClick={()=>manage('logout',device)}><LogOut/>Đăng xuất</button>
    </div>
  </section>
})
let sequence=0
function idleMachine(limit){
  return {games:0,limit,pendingLimit:true,status:'Sẵn sàng',active:false,lines:[]}
}
function append(data,text,time=stamp()){
  return {...data,lines:[...data.lines.slice(-1499),{text,time,id:++sequence}]}
}
function capacity(){
  return (innerWidth>=925?2:1)*(innerHeight>=684?2:1)
}
function App(){
  const [page,setPage]=useState('monitor'),[mode,setMode]=useState('dark')
  const [cfg,setCfg]=useState({gioi_han_tran:'20',confirm_account:false,adb:'',ports:'',threshold_normal:'0.75',threshold_thoat:'0.65',x_thoat:'1072',y_thoat:'536'})
  const [devices,setDevices]=useState([]),[machines,setMachines]=useState({})
  const [notice,setNotice]=useState('Chưa kết nối'),[scanning,setScanning]=useState(false)
  const [focus,setFocus]=useState(null),[offset,setOffset]=useState(0),[size,setSize]=useState(capacity)
  const [ask]=useState(()=>createConfirm()),[ready,setReady]=useState(false)
  const [intent,setIntent]=useState({op:'start',count:0})
  const [countText,setCountText]=useState('')
  const countRef=useRef('')
  function enterCount(value){countRef.current=value;setCountText(value)}
  const editing=intent.op==='limit'
  const played=intent.active?(machines[intent.device]?.games??0):0
  const invalidCount=editing&&(countText===''?intent.active:(!/^[1-9][0-9]{0,8}$/.test(countText)||Number(countText)<=played))
  const [directLabel,setDirectLabel]=useState('')
  const labelRef=useRef('')
  function enterLabel(value){labelRef.current=value;setDirectLabel(value)}
  const badLabel=directLabel.trim().length>64||/^[#]|[\s|:;,]/.test(directLabel.trim())
  const [history,setHistory]=useState([])
  const [excelBusy,setExcelBusy]=useState(false)
  const [historyVersion,setHistoryVersion]=useState(0)
  useEffect(()=>{
    if(page!=='accounts')return
    let active=true
    const timer=setTimeout(()=>{
      rpc('history').then(rows=>{if(active)setHistory(rows)}).catch(e=>setNotice(e.message))
    },historyVersion?150:0)
    return ()=>{active=false;clearTimeout(timer)}
  },[page,historyVersion])
  const [paused,setPaused]=useState(false),[stopping,setStopping]=useState(false)
  const [scanError,setScanError]=useState(''),[dirtyScan,setDirtyScan]=useState(false)
  const pending=useRef(null),starting=useRef(false)
  const active=devices.filter(d=>machines[d]?.active)
  const pausedCount=paused?active.length:active.filter(d=>machines[d].paused).length
  const busy=active.length>0
  useEffect(()=>{if(!busy){setPaused(false);setStopping(false)}},[busy])
  const locked=busy||scanning
  const count=Math.ceil(devices.length/size),index=Math.min(Math.floor(offset/size),Math.max(0,count-1))
  const shown=focus?[focus]:devices.slice(index*size,(index+1)*size)
  function modify(device,fn){setMachines(old=>({...old,[device]:fn(old[device]??idleMachine(20))}))}
  useEffect(()=>{
    const onResize=()=>setSize(capacity()),onKey=e=>{if(e.key==='Escape')setFocus(null)}
    window.addEventListener('resize',onResize);window.addEventListener('keydown',onKey)
    return ()=>{window.removeEventListener('resize',onResize);window.removeEventListener('keydown',onKey)}
  },[])
  useEffect(()=>{
    const scheme=matchMedia('(prefers-color-scheme: light)')
    const apply=()=>document.documentElement.dataset.theme=mode==='system'?(scheme.matches?'light':'dark'):mode
    apply();scheme.addEventListener('change',apply)
    return ()=>scheme.removeEventListener('change',apply)
  },[mode])
  useEffect(()=>{
    function receive(raw){
      const e=JSON.parse(raw)
      if(e.kind==='devices'){
        setScanning(false)
        if(!e.append){setFocus(null);setOffset(0)}
        setDevices(e.devices)
        setMachines(old=>Object.fromEntries(e.devices.map(d=>[d,old[d]??idleMachine(20)])))
        const error=e.error||(!e.devices.length?'Chưa thấy thiết bị. Hãy kiểm tra ADB rồi quét lại.':'')
        setScanError(error);setDirtyScan(false)
        const restartedMsg=e.restarted?.length?' · Đã giải phóng '+e.restarted.length+' máy vừa khởi động lại':''
        const msg=error||(e.append?(e.added?.length?'Đã thêm '+e.added.length+' máy (tổng '+e.devices.length+' máy)':'Không tìm thấy máy mới (đang có '+e.devices.length+' máy)'):'Đã kết nối '+e.devices.length+' máy')+restartedMsg
        setNotice(msg)
        if(error)pending.current?.reject(new Error(error))
        else pending.current?.resolve()
        pending.current=null
      }else if(e.kind==='start'){
        setPaused(false);setStopping(false)
        setHistoryVersion(v=>v+1)
        setMachines(old=>Object.fromEntries(e.devices.map(d=>{
          const current=old[d]??idleMachine(e.limit)
          if(!e.targets.includes(d))return [d,current]
          const working=e.assigned.includes(d)
          const name=e.labels?.[d]??e.label, manual=e.manualLimits?.[d]
          const checking=e.autoTribute&&!manual
          const devGames=e.savedGamesMap?.[d]??e.savedGames??0
          const devLimit=e.limitsMap?.[d]??manual??e.limit
          return [d,append({...current,games:devGames,limit:devLimit,pendingLimit:checking,paused:false,
            name,label:name,manual:!!manual,nextLimit:null,number:null,total:null,gate:null,active:working,
            status:working?(checking?'Đang kiểm tra nhiệm vụ':'Đang chạy'):'Không có lượt'},working?'Đang kiểm tra tiến độ đã lưu…':'Không còn tài khoản để phân cho máy này.')]
        })))
        setNotice(e.targets.length===1?'Đã bắt đầu trên '+e.targets[0]:'Điều khiển tất cả máy')
      }else if(e.kind==='pause_device'){
        modify(e.device,m=>append({...m,paused:e.paused},e.paused?'Tạm dừng máy. Giữ nguyên tiến độ.':'Tiếp tục máy. Đang kiểm tra lại màn hình.'))
      }else if(e.kind==='device_action'){
        modify(e.device,m=>append({...m,active:true,paused:false,gate:null,status:e.status},e.status))
      }else if(e.kind==='account'){
        modify(e.device,m=>({...m,name:e.name,label:e.name,number:e.number,total:e.total,games:e.games,status:'Nhận tài khoản',gate:null}))
      }else if(e.kind==='label'){
        modify(e.device,m=>({...m,name:e.name,label:e.name,gate:null}))
      }else if(e.kind==='limit'){
        modify(e.device,m=>({...m,games:e.games??m.games,limit:e.limit,manual:e.manual,pendingLimit:false,status:'Đang chạy',gate:null}))
        setHistoryVersion(v=>v+1)
      }else if(e.kind==='phase'){
        modify(e.device,m=>({...m,status:e.status,gate:e.gate}))
      }else if(e.kind==='agent'){
        modify(e.device,m=>append({...m,paused:e.paused??m.paused},'AI • '+e.text,e.time))
        setNotice(e.device+' · AI • '+e.text)
      }else if(e.kind==='excel'){
        setExcelBusy(false)
        setNotice(e.message)
        setHistoryVersion(v=>v+1)
      }else if(e.kind==='completed'||e.kind==='history'){
        setHistoryVersion(v=>v+1)
      }else if(e.kind==='log'){
        modify(e.device,m=>append({...m,games:e.games??m.games},e.text,e.time))
      }else if(e.kind==='end'){
        modify(e.device,m=>({...m,status:e.status,pendingLimit:m.pendingLimit&&e.status!=='done',gate:null,active:false,paused:false,manual:false}))
        setHistoryVersion(v=>v+1)
        setNotice(e.device+' · '+e.status)
      }
    }
    bridge.then(api=>api.update.connect(receive))
    rpc('ready').then(async r=>{
      setCfg(c=>({...c,adb:r.adb,gioi_han_tran:String(r.limit)}));setReady(true)
    }).catch(e=>setNotice(e.message))
  },[])
  function update(key,value){
    setCfg(old=>({...old,[key]:value}))
    if(['adb','ports'].includes(key))setDirtyScan(true)
  }
  function navigate(next){setPage(next)}
  function scan(stay=false,more=false){
    if((more?scanning:locked)||pending.current||!ready)return
    setScanning(true);setNotice(more?'Đang quét thêm máy…':'Đang quét ADB…');setScanError('');if(stay!==true)setPage('monitor')
    return new Promise((resolve,reject)=>{
      pending.current={resolve,reject}
      rpc(more?'scan_more':'scan',{adb:cfg.adb,ports:cfg.ports}).catch(e=>{
        pending.current=null;setScanning(false);setScanError(e.message);setNotice(e.message);reject(e)
      })
    })
  }
  const settingsOK=['threshold_normal','threshold_thoat'].every(k=>Number(cfg[k])>=.1&&Number(cfg[k])<=1)&&['x_thoat','y_thoat'].every(k=>/^-?\d+$/.test(cfg[k]))
  async function editLimit(device){
    if(starting.current)return
    starting.current=true
    const m=machines[device]
    try{
      enterCount(String(m.active?(m.pendingLimit?'':m.limit):(m.nextLimit??'')))
      setIntent({op:'limit',device,active:m.active})
      if(!await ask())return
      const limit=countRef.current?Number(countRef.current):null
      if(m.active){
        await rpc('set_limit',{device,label:m.name,limit})
        setNotice(m.paused||paused?'Sẽ áp dụng khi tiếp tục máy.':'Đã gửi số trận cho '+device)
      }else{
        modify(device,prev=>({...prev,nextLimit:limit}))
        setNotice(limit?'Lượt tới trên '+device+' sẽ chạy '+limit+' trận.':'Đã bật lại Tri Ân cho '+device)
      }
    }catch(e){setNotice(e.message)}finally{starting.current=false}
  }
  async function start(device,account){
    if(scanning||paused||stopping||starting.current||!devices.length||(device?machines[device].active:busy))return
    if(!settingsOK||dirtyScan){setPage('settings');setNotice(dirtyScan?'Hãy quét lại sau khi thay đổi kết nối.':'Kiểm tra lại cấu hình.');return}
    starting.current=true
    try{
      enterLabel('')
      const manualLimits=Object.fromEntries((device?[device]:devices).filter(d=>machines[d].nextLimit).map(d=>[d,machines[d].nextLimit]))
      setIntent({op:'start',device,manualLimits,account})
      if(!await ask()){setNotice('Đã hủy yêu cầu bắt đầu.');return}
      await rpc('start',{confirmed:true,direct:true,config:cfg,devices,device,manualLimits,excelKey:account?.key,
        label:device?labelRef.current.trim():undefined})
    }catch(e){setNotice(e.message)}finally{starting.current=false}
  }
  async function startBatch(assignments){
    if(scanning||paused||stopping||starting.current||!devices.length||!assignments?.length)return
    if(!settingsOK||dirtyScan){setPage('settings');setNotice(dirtyScan?'Hãy quét lại sau khi thay đổi kết nối.':'Kiểm tra lại cấu hình.');return}
    starting.current=true
    try{
      await rpc('start_batch',{confirmed:true,config:cfg,devices,assignments})
      setPage('monitor')
    }catch(e){setNotice(e.message)}finally{starting.current=false}
  }
  function focusDevice(device){
    const idx=devices.indexOf(device)
    if(idx<0)return
    setOffset(idx)
    setFocus(device)
    setPage('monitor')
  }
  async function manage(op,device){
    if(starting.current)return
    starting.current=true
    try{
      if(op==='logout'){
        setIntent({op,device})
        if(!await ask())return
      }
      if(op==='pause_device'){
        await rpc(op,{device,paused:!machines[device].paused})
      }else await rpc(op,{device,confirmed:true})
    }catch(e){setNotice(e.message)}finally{starting.current=false}
  }
  async function control(op){
    try{
      const result=await rpc(op)
      const status=op==='stop'?'Đang dừng':result?'Tạm dừng':'Đang chạy'
      setPaused(op==='pause'&&result);setStopping(op==='stop')
      for(const d of active)modify(d,m=>m.active?append(m,op==='pause'&&!result&&m.paused?'Máy vẫn tạm dừng riêng.':status):m)
      setNotice(op==='pause'&&!result?'Đã bỏ tạm dừng chung':status+' trên '+active.length+' máy')
    }catch(e){setNotice(e.message)}
  }
  function input(key,title,props={}){
    return <TextField name={key} title={title} value={cfg[key]} disabled={locked} onChange={v=>update(key,v)} {...props}/>
  }
  const home=page==='monitor'&&!devices.length
  return <div className={'shell '+(home?'home':'work')}>
    <img className="scene" src={lake} alt=""/><div className="shade"/>
    <header>
      <div className="brand">{mark()}TFT Auto Bot</div>
      <GlassTabs aria-label="Điều hướng" value={page} onValueChange={navigate} options={pages}
        className="bg-white/85! dark:bg-slate-950/45! dark:[&_button]:text-slate-100! [&_button]:text-slate-800!" highlightClassName="bg-white dark:bg-[#435d6a]"/>
      <div className="themes"><GlassButtonGroup aria-label="Giao diện" material="clear">
        {modes.map(([id,label,Icon])=><IconAction key={id} title={label} aria-pressed={mode===id} onClick={()=>setMode(id)}><Icon/></IconAction>)}
      </GlassButtonGroup></div>
    </header>
    {home&&<main className="welcome">
      <div className="hero">
        <h1>Kết nối giả lập</h1>
        <p>Mở MuMu hoặc LDPlayer và bật ADB để theo dõi từng máy trong một cửa sổ.</p>
        <div className="scanRow">
          <GlassActionButton size="lg" material="tinted" className={accent} disabled={!ready}
            icon={<ScanLine/>} onAction={scan} pendingLabel="Đang quét" successLabel="Đã kết nối" errorLabel="Quét lại" resetAfter={1400}>
            Quét thiết bị
          </GlassActionButton>
          <GlassButton size="lg" material="clear" onClick={()=>navigate('settings')} icon={<Settings2/>} iconPosition="start">Cấu hình ADB</GlassButton>
        </div>
        {scanError&&<p className="scanError" role="alert">{scanError}</p>}
      </div>
    </main>}
    {page==='monitor'&&devices.length>0&&<main className="dashboard">
      <div className="tools">
        <h1>{devices.length} máy <small>{!busy?'đã kết nối':stopping?'· '+active.length+' đang dừng':
          [active.length>pausedCount&&(active.length-pausedCount)+' đang chạy',pausedCount>0&&pausedCount+' tạm dừng'].filter(Boolean).map(s=>'· '+s).join(' ')}</small></h1>
        <div className="actions">
          <GlassButton disabled={scanning||!ready} icon={<ScanLine/>} iconPosition="start" onClick={()=>scan(true,true)?.catch(()=>{})}>{scanning?'Đang quét':'Quét thêm máy'}</GlassButton>
          <GlassButton disabled={locked} icon={<RotateCw/>} iconPosition="start" onClick={()=>scan()?.catch(()=>{})}>{scanning?'Đang quét':'Quét lại'}</GlassButton>
          <GlassButtonGroup aria-label="Điều khiển bot" material="clear">
            <IconAction title={paused?'Tiếp tục':'Tạm dừng'} disabled={!busy||stopping} onClick={()=>control('pause')}>{paused?<Play/>:<Pause/>}</IconAction>
            <GlassButtonGroupSeparator/>
            <IconAction title="Dừng" disabled={!busy||stopping} onClick={()=>control('stop')}><Square/></IconAction>
          </GlassButtonGroup>
          <GlassButton material="tinted" className={accent} disabled={locked} icon={<Play/>} iconPosition="start" onClick={()=>start()}>Bắt đầu tất cả</GlassButton>
        </div>
      </div>
      <div className={'terminals n'+shown.length}>
        {shown.map(d=><LogPane key={d} device={d} number={devices.indexOf(d)+1} data={machines[d]} focus={focus===d} paused={paused} stopping={stopping}
          toggle={()=>{setOffset(devices.indexOf(d));setFocus(focus?null:d)}} notify={setNotice} scanning={scanning} start={start} manage={manage} editLimit={editLimit}/>)}
      </div>
    </main>}
    {page==='settings'&&<main className="formPage">
      <section className="sheet">
        <div className="sheetHead"><h1>Cấu hình</h1>
        <GlassButton material="tinted" className={accent} disabled={locked} onClick={()=>scan()?.catch(()=>{})} icon={<ScanLine/>} iconPosition="start">Quét thiết bị</GlassButton></div>
        <div className="fields">
          {input('ports','Cổng MuMu',{placeholder:'Tự quét hoặc nhập 16416, 16448'})}
          <div className="path">{input('adb','Đường dẫn ADB')}
            <GlassButton material="tinted" className={panelButton} disabled={locked} icon={<FolderOpen/>} iconPosition="start" onClick={async()=>{const p=await rpc('browse');if(p)update('adb',p)}}>Chọn tệp</GlassButton>
          </div>
          {input('threshold_normal','Ngưỡng nhận diện')}{input('threshold_thoat','Ngưỡng nút thoát')}
          {input('x_thoat','Tọa độ X dự phòng')}{input('y_thoat','Tọa độ Y dự phòng')}
        </div>
        <p className="helper">{locked?'Có thể chỉnh cấu hình khi bot dừng và quét xong.':!settingsOK?'Nhập ngưỡng từ 0.1 đến 1 và tọa độ nguyên.':dirtyScan?'Đã thay đổi kết nối. Quét lại để cập nhật danh sách máy.':'Thay đổi áp dụng cho lần chạy tiếp theo.'}</p>
      </section>
    </main>}
    {page==='accounts'&&<AccountHistory rows={history} machines={machines} devices={devices}
      paused={paused} stopping={stopping} scanning={scanning} excelBusy={excelBusy}
      rpc={rpc} notify={setNotice} onStart={start} onStartBatch={startBatch} onScan={()=>scan(true)?.catch(()=>{})} onScanMore={()=>scan(true,true)?.catch(()=>{})}
      onFocusDevice={focusDevice} onStopDevice={d=>manage('stop',d)}
      onExcel={async(op,data)=>{
        setExcelBusy(true)
        try{if(!await rpc(op,data))setExcelBusy(false)}
        catch(e){setExcelBusy(false);setNotice(e.message)}
      }} onPause={d=>manage('pause_device',d)}/>}
    <footer>
      <div className="notice" role="status"><i className={busy?'live':''}/><span title={notice}>{notice}</span></div>
      {page==='monitor'&&count>1&&!focus&&<div className="pages">
        <GlassButton size="sm" aria-label="Trang trước" disabled={!index} onClick={()=>setOffset((index-1)*size)} icon={<ChevronLeft/>}/>
        {index+1} / {count}
        <GlassButton size="sm" aria-label="Trang sau" disabled={index+1===count} onClick={()=>setOffset((index+1)*size)} icon={<ChevronRight/>}/>
      </div>}
      <GlassButton material="clear" icon={<Target/>} iconPosition="start" onClick={()=>navigate('settings')}>Tự động · Tri Ân</GlassButton>
    </footer>
    <GlassDialog alert controller={ask.controller}>
      <GlassDialogContent dim={0.42}>
        <GlassDialogTitle>{editing?'Đặt số trận · Máy '+pad(devices.indexOf(intent.device)+1):intent.device?
          (intent.op==='logout'?'Đăng xuất trên Máy ':'Bắt đầu Máy ')+pad(devices.indexOf(intent.device)+1)+'?':
          'Chạy bot trên '+devices.length+' máy?'}</GlassDialogTitle>
        <GlassDialogDescription>{editing?
          (intent.active?'Đã chơi '+played+' trận. Nhập tổng số trận cho lượt hiện tại, gồm cả số đã chơi.':
          'Chỉ áp dụng cho lượt kế tiếp trên máy này. Để trống để bot tự đọc Nhiệm Vụ Tri Ân.'):
          intent.op==='logout'?
          'Bot sẽ dừng trên máy này và đăng xuất tài khoản đang mở. Tiến độ được giữ lại. Hãy về sảnh trước khi đăng xuất.':
          intent.account?'Đảm bảo máy đang ở sảnh (hoặc màn hình đăng nhập). Bot sẽ tự đăng xuất tài khoản cũ, đăng nhập '+intent.account.name+
            (intent.manualLimits?.[intent.device]?' và chạy '+intent.manualLimits[intent.device]+' trận.':', quét Nhiệm Vụ Tri Ân và chạy tự động.'):
          intent.manualLimits?.[intent.device]?'Bot sẽ tự tạo tên mới và chạy thử '+intent.manualLimits[intent.device]+' trận, bỏ qua Tri Ân cho lượt này.':
          intent.device?(directLabel.trim()?'Bot sẽ dùng tên bạn chọn và đọc Nhiệm Vụ Tri Ân.':'Bot tự tạo tên riêng cho lượt này và đọc Nhiệm Vụ Tri Ân để chơi số trận còn thiếu.'):
          'Mỗi máy có tên riêng tự sinh. Máy được đặt số trận thủ công sẽ bỏ qua Tri Ân trong lượt này.'}</GlassDialogDescription>
        {editing&&<div className="matchPrompt">
          <label htmlFor="match-count">Tổng số trận</label>
          <input id="match-count" inputMode="numeric" autoComplete="off" maxLength={9}
            placeholder={intent.active?'Số trận':'Tự động'} value={countText} aria-invalid={invalidCount}
            onFocus={e=>e.target.select()} onChange={e=>enterCount(e.target.value.trim())}/>
          {invalidCount?<small role="alert">Nhập số nguyên lớn hơn {played}.</small>:
            countText&&<small>Còn chơi {Number(countText)-played} trận. Lượt sau tự động đọc Tri Ân.</small>}
          {!intent.active&&countText&&<button type="button" className="autoReset" onClick={()=>enterCount('')}>Dùng Tri Ân tự động</button>}
        </div>}
        {intent.op==='start'&&!intent.account&&intent.device&&!intent.manualLimits?.[intent.device]&&<details className="resumeName" onToggle={e=>{if(!e.currentTarget.open)enterLabel('')}}>
          <summary>Dùng lại tên cũ (tùy chọn)</summary>
          <div className="matchPrompt"><label className="directName">Tên lượt cũ
            <input autoComplete="off" spellCheck={false} placeholder="Để trống để tự sinh tên" value={directLabel}
              onPaste={e=>{e.preventDefault();enterLabel(e.clipboardData.getData('text').trim())}}
              onChange={e=>enterLabel(e.target.value)}/>
          </label>
          {badLabel&&<small role="alert">Chỉ nhập một tên viết liền, tối đa 64 ký tự.</small>}
          </div>
        </details>}
        <div className="min-h-0 overflow-y-auto max-h-32 text-center font-mono text-xs">{(intent.device?[intent.device]:devices).map(d=><div key={d}>{d}{intent.op==='start'&&!intent.device&&(intent.manualLimits?.[d]?' · '+intent.manualLimits[d]+' trận':' · Tri Ân')}</div>)}</div>
        <GlassDialogFooter>
          <GlassDialogClose>Hủy</GlassDialogClose>
          <GlassDialogClose variant="solid" value="confirm" disabled={invalidCount||(intent.op==='start'&&!!intent.device&&badLabel)}>
            {editing?'Áp dụng':intent.op==='logout'?'Đăng xuất':intent.device?'Tiếp tục':'Xác nhận'}
          </GlassDialogClose>
        </GlassDialogFooter>
      </GlassDialogContent>
    </GlassDialog>
  </div>
}

createRoot(document.getElementById('root')).render(<App/>)
