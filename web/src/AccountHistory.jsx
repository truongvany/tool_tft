import React, {useEffect, useMemo, useRef, useState} from 'react'
import {Search, CheckCircle2, CircleStop, Activity, AlertCircle, LogOut, UsersRound, Pause, Play,
  Eye, EyeOff, FileUp, Download, Trash2, MonitorPlay, RefreshCw, Clock, ChevronLeft, ChevronRight, Layers} from 'lucide-react'

const groups = ['Tất cả', 'Đang chạy', 'Hoàn tất', 'Đã dừng', 'Lỗi', 'Tạm dừng', 'Chưa chạy']
const icons = [null, Activity, CheckCircle2, CircleStop, AlertCircle, Pause, Clock]
const hues = [187, 38, 267, 146, 333, 211, 77, 12]
const groupOf = s => s === 'Chưa chạy' ? 6 : s === 'Tạm dừng' ? 5 : s === 'done' ? 2 : s === 'Đã dừng' ? 3 : s.startsWith('Lỗi') ? 4 : 1
const clock = new Intl.DateTimeFormat('vi-VN', {hour:'2-digit', minute:'2-digit'})
const date = new Intl.DateTimeFormat('vi-VN', {day:'2-digit',month:'2-digit',year:'numeric'})


function Password({row,rpc,notify}){
  const [value,setValue]=useState(null)
  const [waiting,setWaiting]=useState(false)
  if(!row.hasSecret)return <span className="noSecret">—</span>
  async function toggle(){
    if(value!==null){setValue(null);return}
    setWaiting(true)
    try{setValue(await rpc('reveal_password',{key:row.key}))}
    catch(e){notify(e.message)}
    finally{setWaiting(false)}
  }
  const label=value===null?'Hiện mật khẩu':'Ẩn mật khẩu'
  return <div className="passwordCell">
    <code>{value??'••••••••'}</code>
    <button title={label} aria-label={label+' của '+row.name} disabled={waiting} onClick={toggle}>
      {value===null?<Eye/>:<EyeOff/>}
    </button>
  </div>
}

function Prompt({title,close,children,action}){
  const ref=useRef(null)
  useEffect(()=>{
    const dialog=ref.current
    dialog.showModal()
    return ()=>dialog.close()
  },[])
  return <dialog className="accountPrompt" ref={ref} onCancel={close} aria-labelledby="accountTitle">
    <h2 id="accountTitle">{title}</h2>
    {children}
    <div className="promptActions"><button onClick={close}>Hủy</button>{action}</div>
  </dialog>
}

const pageSize=100
export default React.memo(function AccountHistory({rows,machines,devices,paused,stopping,scanning,excelBusy,rpc,notify,onStart,onStartBatch,onScan,onScanMore,onFocusDevice,onStopDevice,onExcel,onPause}){
  const [filter,setFilter]=useState(0)
  const [query,setQuery]=useState('')
  const [page,setPage]=useState(0)
  const [modal,setModal]=useState(null)
  const [includePasswords,setIncludePasswords]=useState(false)
  const [selectedDevices,setSelectedDevices]=useState([])
  const names=useMemo(()=>{
    const map=new Map()
    for(const {name} of [...rows].sort((a,b)=>a.id-b.id)){
      if(!map.has(name)) map.set(name,map.size)
    }
    return map
  },[rows])
  const needle=query.trim().toLowerCase()
  const matches=useMemo(()=>rows.filter(r=>r.name.toLowerCase().includes(needle)||r.device.includes(needle)).map(row=>{
    const m=machines[row.device]
    if(!row.active||row.status!=='Đang chạy'||!m?.active||m.name!==row.name)return row
    const canPause=!['Đang dừng','Dừng để đăng xuất','Đang đăng xuất'].includes(m.status)
    return {...row,canPause,liveStatus:m.status,status:paused||m.paused?'Tạm dừng':row.status}
  }),[rows,needle,machines,paused])
  const counts=useMemo(()=>groups.map((_,i)=>i?matches.filter(r=>groupOf(r.status)===i).length:matches.length),[matches])
  const visible=useMemo(()=>matches.filter(r=>!filter||groupOf(r.status)===filter),[matches,filter])
  const runnable=useMemo(()=>visible.filter(r=>r.imported&&!r.active&&groupOf(r.status)!==2),[visible])
  const totalGames=useMemo(()=>visible.reduce((sum,r)=>sum+r.games,0),[visible])
  const users=useMemo(()=>new Set(visible.map(r=>r.name)).size,[visible])
  const pages=Math.ceil(visible.length/pageSize)
  const current=Math.min(page,Math.max(0,pages-1))
  const start=current*pageSize
  const hasRunning=devices.some(d=>machines[d]?.active)
  const idleDevices=devices.filter(d=>!machines[d]?.active)
  const canScan=!scanning
  const hasActive=rows.some(r=>r.active)
  const close=()=>setModal(null)
  function openBatch(){
    setSelectedDevices(idleDevices)
    setModal({kind:'batch'})
  }
  useEffect(()=>{
    if(modal?.kind!=='batch')return
    setSelectedDevices(prev=>{
      const valid=prev.filter(d=>!machines[d]?.active&&devices.includes(d))
      const added=idleDevices.filter(d=>!prev.includes(d))
      return prev.length?[...valid,...added]:idleDevices
    })
  },[devices.join(','),hasRunning])
  const batchPairs=useMemo(()=>{
    const picked=devices.filter(d=>selectedDevices.includes(d)&&!machines[d]?.active)
    return picked.slice(0,runnable.length).map((device,i)=>({device,account:runnable[i]}))
  },[devices,selectedDevices,machines,runnable])
  async function remove(){
    close()
    try{
      const count=await rpc('delete_accounts',{confirmed:true,keys:modal.keys,all:modal.all})
      notify('Đã xóa '+count+' dòng.')
    }catch(e){notify(e.message)}
  }
  function exportRows(){
    close()
    onExcel('export_excel',{keys:visible.map(row=>row.key),group:filter,includePasswords})
  }
  return <main className="formPage">
    <section className="sheet history" aria-label="Tài khoản">
      <div className="historyTitle">
        <h1>Tài khoản</h1>
        <label className="historySearch"><Search size={16}/>
          <input type="search" aria-label="Tìm tên hoặc cổng máy" placeholder="Tên hoặc cổng máy"
            value={query} onChange={e=>{setQuery(e.target.value);setPage(0)}}/>
        </label>
        <button className="primary" disabled={scanning||paused||stopping||excelBusy||!runnable.length}
          title="Chọn nhiều máy để chạy nhiều tài khoản cùng lúc" onClick={openBatch}>
          <Layers/>Chạy nhiều máy</button>
        <button disabled={excelBusy} onClick={()=>setModal({kind:'import'})}>
          <FileUp/>Nhập Excel</button>
        <button disabled={excelBusy||!visible.length} onClick={()=>{setIncludePasswords(false);setModal({kind:'export'})}}>
          <Download/>Xuất Excel</button>
        <button className="danger" disabled={!rows.length||hasActive||excelBusy}
          title={hasActive?'Hãy kết thúc các lượt đang chạy trước khi xóa tất cả':'Xóa tất cả tài khoản và lịch sử'}
          onClick={()=>setModal({kind:'delete',all:true,keys:rows.map(r=>r.key)})}>
          <Trash2/>Xóa tất cả</button>
      </div>
      <div className="historyFilters" role="group" aria-label="Lọc lượt chạy">
        {[0,6,1,5,2,3,4].map(i=>
          <button key={i} className={'state'+i} aria-pressed={filter===i} onClick={()=>{setFilter(i);setPage(0)}}>
            {groups[i]}<span>{counts[i]}</span>
          </button>)}
      </div>
      <div className="historyList">
        <table aria-label="Tài khoản và lượt chạy">
          <colgroup><col className="indexCol"/><col/><col className="passCol"/><col className="gameCol"/>
            <col className="stateCol"/><col className="timeCol"/><col className="actionCol"/></colgroup>
          <thead><tr><th>STT</th><th>Tài khoản / Máy</th><th>Mật khẩu</th><th>Số trận</th>
            <th>Trạng thái</th><th className="timeCol">Cập nhật</th><th>Thao tác</th></tr></thead>
          <tbody>{visible.slice(start,start+pageSize).map((row,i)=>{
            const n=names.get(row.name)
            const hue=n<hues.length?hues[n]:(n*137.508)%360
            const group=groupOf(row.status)
            const Icon=row.status==='Đang đăng xuất'?LogOut:icons[group]
            const updated=new Date(row.updated*1000)
            const pauseLabel=group===5?'Tiếp tục':'Tạm dừng'
            const devIdx=row.device?devices.indexOf(row.device):-1
            const devTag=devIdx>=0?'Máy '+String(devIdx+1).padStart(2,'0'):row.device
            return <tr className="historyRow" key={row.key} style={{'--hue':hue}}>
              <td><span className="runIndex">{String(start+i+1).padStart(2,'0')}</span></td>
              <td><div className="runName"><b>{row.name}</b><code>{row.device?(devIdx>=0?devTag+' · '+row.device:row.device):'Chưa gán máy'}</code></div></td>
              <td><Password row={row} rpc={rpc} notify={notify}/></td>
              <td><div className="runGames">{row.target?
                <><span><strong>{row.games}</strong> / {row.target}</span>
                  <progress aria-label={'Tiến độ '+row.name} value={row.games} max={row.target}/></>:
                <span>{group===2||row.status==='Đang đăng xuất'?'Đã đủ 20/20':row.games?row.games+' trận':'—'}</span>}</div></td>
              <td><span className={'runState state'+group+(row.liveStatus&&['Màn hình đen','Mất kết nối','Mất kết nối game'].includes(row.liveStatus)?' alert':'')}><Icon size={14}/>{group===2?'Hoàn tất':(group===1&&row.liveStatus?row.liveStatus:row.status)}</span></td>
              <td className="timeCol"><time dateTime={updated.toISOString()}>{clock.format(updated)}<small>{date.format(updated)}</small></time></td>
              <td><div className="accountActions">
                {row.active&&devTag&&<button title={'Mở log '+devTag+' ở tab Theo dõi'} aria-label={'Xem log '+devTag} onClick={()=>onFocusDevice?.(row.device)}>
                  <MonitorPlay/><span>{devTag}</span></button>}
                {!!row.imported&&!row.active&&group!==2&&<button disabled={scanning||paused||stopping}
                  title="Chọn máy" aria-label={'Chọn máy cho '+row.name} onClick={()=>setModal({kind:'assign',row})}>
                  <MonitorPlay/><span>Chọn máy</span></button>}
                {!!row.imported&&!row.active&&group===2&&<button disabled={excelBusy}
                  title="Chuyển lại thành chưa xong để chạy tiếp" aria-label={'Mở lại '+row.name}
                  onClick={async()=>{
                    try{await rpc('reopen_account',{key:row.key});notify('Đã mở lại tài khoản '+row.name+'.')}
                    catch(e){notify(e.message)}
                  }}>
                  <RefreshCw/><span>Mở lại</span></button>}
                {row.canPause&&<button className="historyPause" disabled={paused||stopping}
                  title={paused?'Hãy tiếp tục cả nhóm trên thẻ Theo dõi':pauseLabel}
                  aria-label={pauseLabel+' '+row.name+' '+row.device} onClick={()=>onPause(row.device)}>
                  {group===5?<Play/>:<Pause/>}<span>{pauseLabel}</span></button>}
                {row.active&&<button className="historyStop" disabled={stopping||row.liveStatus==='Đang dừng'}
                  title={'Kết thúc '+devTag} aria-label={'Kết thúc '+row.name+' '+row.device} onClick={()=>onStopDevice?.(row.device)}>
                  <CircleStop/><span>Dừng</span></button>}
                <button className="danger" disabled={row.active||excelBusy} title={row.active?'Dừng máy trước khi xóa':'Xóa dòng này'}
                  aria-label={'Xóa '+row.name} onClick={()=>setModal({kind:'delete',row,keys:[row.key],all:false})}><Trash2/></button>
              </div></td>
            </tr>
          })}</tbody>
        </table>
        {!visible.length&&<div className="historyEmpty"><UsersRound size={30}/>
          {!rows.length?'Nhập Excel để thêm tài khoản hoặc bắt đầu một lượt từ thẻ Theo dõi.':'Không có tài khoản phù hợp.'}</div>}
      </div>
      <div className="historyTotal" aria-live="polite">
        <span>{users} tài khoản · {visible.length} lượt · <strong>{totalGames}</strong> trận</span>
        {pages>1&&<div className="accountActions">
          <button aria-label="Trang trước" disabled={!current} onClick={()=>setPage(current-1)}><ChevronLeft/></button>
          {current+1} / {pages}
          <button aria-label="Trang sau" disabled={current+1>=pages} onClick={()=>setPage(current+1)}><ChevronRight/></button>
        </div>}
        <span>{excelBusy?'Đang xử lý Excel…':'Xuất theo bộ lọc hiện tại'}</span>
      </div>
      {modal?.kind==='import'&&<Prompt title="Nhập tài khoản Excel" close={close}
        action={<button className="primary" onClick={()=>{close();onExcel('import_excel',{})}}>Chọn file .xlsx</button>}>
        <p>Mỗi dòng gồm <b>cột A là tài khoản</b> và <b>cột B là mật khẩu</b>. Tool đọc các trang tính đang hiện, có hoặc không có tiêu đề.</p>
        <p>Hãy dùng định dạng Text để giữ số 0 ở đầu ô. Tên trùng sẽ giữ mật khẩu và tiến độ cũ.</p>
        <p className="caution">Mật khẩu lưu trên máy dưới dạng văn bản, không mã hóa.</p>
      </Prompt>}
      {modal?.kind==='export'&&<Prompt title={'Xuất Excel · '+groups[filter]} close={close}
        action={<button className="primary" disabled={!visible.length||excelBusy} onClick={exportRows}>Chọn nơi lưu</button>}>
        <p>Xuất <b>{visible.length} dòng</b> khớp với bộ lọc{needle?' và từ khóa “'+query.trim()+'”':''} trên tất cả các trang.</p>
        {visible.some(r=>r.hasSecret)&&<label><input type="checkbox" checked={includePasswords}
          onChange={e=>setIncludePasswords(e.target.checked)}/>Kèm mật khẩu chưa mã hóa</label>}
        <p className="caution">{includePasswords?'Ai mở file cũng đọc được mật khẩu.':'Cột mật khẩu sẽ để trống.'}</p>
      </Prompt>}
      {modal?.kind==='delete'&&<Prompt title={modal.all?'Xóa tất cả tài khoản?':'Xóa tài khoản này?'} close={close}
        action={<button className="remove" onClick={remove}>Xóa {modal.keys.length} dòng</button>}>
        <p>{modal.all?'Xóa toàn bộ tài khoản và lịch sử ở mọi trạng thái, kể cả các dòng đang bị lọc.':
          'Xóa '+modal.row.name+' · '+(modal.row.device||'Chưa gán máy')+' khỏi danh sách trên máy này.'}</p>
        <p className="caution">Mật khẩu và tiến độ đã lưu cũng sẽ bị xóa. Không thể hoàn tác.</p>
      </Prompt>}
      {modal?.kind==='assign'&&<Prompt title="Chọn máy" close={close}
        action={<button disabled={!canScan} onClick={hasRunning?onScanMore:onScan}><RefreshCw/>{scanning?'Đang quét…':hasRunning?'Quét thêm máy':'Quét máy'}</button>}>
        <p>Chọn máy đang ở sảnh (hoặc màn hình đăng nhập). Bot sẽ tự đăng xuất và đăng nhập <b>{modal.row.name}</b>.</p>
        {!devices.length&&<p className="caution">Chưa tìm thấy máy. Hãy mở giả lập rồi bấm Quét máy.</p>}
        <div className="deviceChoices">{devices.map((device,i)=>
          <button key={device} disabled={machines[device]?.active||scanning||paused||stopping}
            onClick={()=>{close();onStart(device,modal.row)}}>
            <MonitorPlay/>Máy {String(i+1).padStart(2,'0')}<code>{device}</code>
            <span>{machines[device]?.active?'Đang bận':machines[device]?.nextLimit?machines[device].nextLimit+' trận':'Tự động'}</span>
          </button>)}</div>
      </Prompt>}
      {modal?.kind==='batch'&&<Prompt title="Chạy nhiều máy" close={close}
        action={<>
          <button disabled={!canScan} onClick={hasRunning?onScanMore:onScan}><RefreshCw/>{scanning?'Đang quét…':hasRunning?'Quét thêm máy':'Quét máy'}</button>
          <button className="primary" disabled={!batchPairs.length||scanning||paused||stopping}
            onClick={()=>{close();onStartBatch(batchPairs.map(p=>({device:p.device,excelKey:p.account.key})))}}>
            <Play/>Bắt đầu {batchPairs.length} máy</button>
        </>}>
        <p>Gán tự động 1-1 từ danh sách <b>{groups[filter]}</b> ({runnable.length} tài khoản sẵn sàng). Mỗi máy chạy tiếp tiến độ đã lưu và tự nhận tài khoản kế tiếp khi xong.</p>
        {!devices.length&&<p className="caution">Chưa tìm thấy máy. Hãy mở giả lập rồi bấm Quét máy.</p>}
        {devices.length>0&&<>
          <div className="batchToolbar">
            <span>Đã chọn {selectedDevices.filter(d=>!machines[d]?.active).length}/{idleDevices.length} máy rảnh</span>
            <button type="button" onClick={()=>setSelectedDevices(selectedDevices.length===idleDevices.length?[]:idleDevices)}>
              {selectedDevices.length===idleDevices.length?'Bỏ chọn tất cả':'Chọn tất cả máy rảnh'}
            </button>
          </div>
          <div className="batchDevices">{devices.map((device,i)=>{
            const active=!!machines[device]?.active
            const checked=!active&&selectedDevices.includes(device)
            return <label key={device} className={active?'busy':''}>
              <input type="checkbox" disabled={active} checked={checked}
                onChange={e=>setSelectedDevices(prev=>e.target.checked?[...prev,device]:prev.filter(x=>x!==device))}/>
              <span>Máy {String(i+1).padStart(2,'0')}</span>
              <code>{device}</code>
              <em>{active?'Đang bận':'Rảnh'}</em>
            </label>
          })}</div>
          {batchPairs.length>0&&<div className="batchPreview">
            {batchPairs.map(({device,account})=><div key={device}>
              <span>Máy {String(devices.indexOf(device)+1).padStart(2,'0')}</span>
              <b>{account.name}</b>
              <small>{account.games}/{account.target||20} trận</small>
            </div>)}
          </div>}
        </>}
      </Prompt>}
    </section>
  </main>
})
