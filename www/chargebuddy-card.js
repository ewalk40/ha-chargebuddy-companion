// ChargeBuddy Companion | standalone Home Assistant dashboard module
const styles = `
*{box-sizing:border-box}
ha-card{--bg:#eff2f7;--paper:white;--ink:#121b2b;--muted:#606e82;--line:#dfe5ed;--blue:#006bd6;--bar:#1389fa;--green:#15b96a;--tint:#eaf4ff;--track:#e9edf3;margin:0;background:var(--bg);color:var(--ink);font:15px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;font-variant-numeric:tabular-nums}

ha-card.dark{color-scheme:dark;--bg:#0d121b;--paper:#191f2b;--ink:#f5f8ff;--line:#323c4b;--muted:#abb9ce;--blue:#6bb6ff;--tint:#192f49;--track:#303947;--green:#30d67d}

button,select,input{font:inherit;color:inherit}
button,select,summary{cursor:pointer}
button,select{background:none;border:0;font-weight:600}
button:hover,summary:hover{color:var(--blue)}
button:focus-visible,summary:focus-visible,select:focus-visible,input:focus-visible{outline:3px solid var(--bar);outline-offset:2px}

svg{width:20px;height:20px;vertical-align:middle;flex-shrink:0}
header,.row,nav,footer,.flex{display:flex;align-items:center;justify-content:space-between;gap:10px}
.flex{justify-content:flex-start}
img{width:42px;height:42px}
header{margin:0 7px 20px}
header b{font-size:19px;letter-spacing:-.6px}
small,.sub,footer{color:var(--muted);font-size:13px}
small{display:block}
header button{padding:10px;border-radius:50%;background:var(--paper)}
article{padding:22px}

nav{background:var(--bg);border-radius:16px;padding:5px;gap:3px}
nav button{flex:1;color:var(--muted);display:flex;align-items:center;justify-content:center;gap:7px;padding:11px 5px;border-radius:12px;font-size:14px}
nav [aria-pressed=true]{color:var(--blue);background:var(--paper);box-shadow:0 2px 5px #1026401a}

h1,h2,h3,p{margin:0}
h1{font-size:27px;letter-spacing:-1px;line-height:1.2}
h2{font-size:18px;letter-spacing:-.45px}
h3{font-size:15px}
.heading{margin:24px 0 17px}
select,input{background:var(--paper);border:1px solid var(--line);border-radius:10px;padding:9px;font-size:14px}
select{color:var(--blue)}

.split,.tiles{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}
.tile,.panel,details{border:1px solid var(--line);border-radius:17px;padding:17px;min-width:0}
.tile strong{display:block;font-size:25px;letter-spacing:-.8px;margin:5px 0 2px;line-height:1.2}
.tile span{font-size:14px;color:var(--muted);font-weight:500}
.tile svg{color:var(--blue);width:16px;margin-right:5px}
.hero{background:linear-gradient(145deg,#0c70df,#054da9);color:#fff;padding:22px;border-radius:20px;display:flex;flex-direction:column;justify-content:space-between;gap:17px}
.hero small{color:#e0efff}
.hero h2{font-weight:600;font-size:15px}
.hero strong{font-size:38px;letter-spacing:-1.6px;line-height:1.2}
.hero strong span{font-size:21px;letter-spacing:0}
.hero button{color:#fff;font-size:13px;padding:0}
.hero button:hover{text-decoration:underline}
.battery{display:flex;gap:3px;height:14px;margin:9px 0 6px;border-radius:5px;overflow:hidden}
.battery i{flex:1;background:#ffffff38}
.battery .base{background:#a6d6ff}
.battery .add{background:#64f4a6}
.panel{margin-top:18px;padding:20px}
.sub{margin-top:5px}
.bars{display:flex;gap:4%;align-items:stretch;margin:22px 0 0;height:163px;background:repeating-linear-gradient(to top,transparent 0,transparent 33px,var(--line) 33px,var(--line) 34px);background-position:0 -26px}
.bars button{flex:1;min-width:0;display:flex;flex-direction:column;justify-content:flex-end;align-items:center;gap:4px;font-size:13px;padding:0;color:var(--muted)}
.bars i{width:67%;max-width:62px;background:var(--green);border-radius:7px 7px 1px 1px;transition:transform .15s;transform-origin:bottom}
.bars button:hover i,.bars [aria-pressed=true] i{transform:scaleX(1.12);box-shadow:0 0 0 3px var(--paper),0 0 0 5px var(--blue)}
.bars b{color:var(--ink);font-size:13px}
.chartnote{background:var(--tint);padding:12px 15px;margin-top:14px;border-radius:11px;font-size:14px}
.link{color:var(--blue);font-size:14px;padding:5px}
.divider{margin:24px 0 12px}
.session{display:grid;grid-template-columns:38px 1fr auto;align-items:center;gap:12px}
.session strong{font-size:16px}
.symbol{background:var(--tint);color:var(--blue);border-radius:12px;display:grid;place-items:center;height:38px}
.end{text-align:right}
summary{list-style:none}
summary::-webkit-details-marker{display:none}
details{margin-top:10px}
details[open] .symbol{background:var(--blue);color:white}
.data{margin:15px 0 0;padding-top:10px;border-top:1px solid var(--line);font-size:14px}
.data .row{padding:5px 0}
.data span{color:var(--muted)}
footer{margin:14px 5px;flex-wrap:wrap}
footer span{display:flex;align-items:center;gap:7px}
footer svg{width:15px}
.empty{text-align:center;padding:36px 12px;color:var(--muted)}

@container(max-width:680px){article{padding:15px;border-radius:21px}
.split{grid-template-columns:minmax(0,1fr)}
.tiles{gap:10px}
.tile{padding:14px}
.tile strong{font-size:22px}
.hero{gap:12px;padding:18px}
.panel,details{padding:14px}
h1{font-size:23px}
nav button{font-size:13px;gap:4px}
nav svg{width:17px}
.bars b,.bars button{font-size:11px}
.bars{gap:1%}
.session{gap:9px}
.session strong{font-size:14px}
small,.sub,footer{font-size:12px}
.chartnote{font-size:13px}
.heading{margin:20px 0 15px}
select{max-width:44%;font-size:13px}
}

@container(max-width:385px){nav svg,.tile svg{display:none}
.tile{padding:11px}
.tile strong{font-size:20px}
.session{grid-template-columns:1fr auto}
.symbol{display:none}
.panel .row{flex-wrap:wrap}
.panel select{max-width:100%}
}


:host{display:block;container-type:inline-size;min-width:0;width:100%;max-width:100%;box-sizing:border-box}
ha-card,article,.tiles,.split,.hero,.panel{min-width:0;width:100%}
@container (min-width:681px){
  article>.tiles{grid-template-columns:repeat(4,minmax(0,1fr))}
}
@container (min-width:1100px){
  .split{grid-template-columns:minmax(320px,2fr) minmax(0,3fr)}
}
@container (max-width:290px){
  .tiles{grid-template-columns:1fr}
  nav{flex-wrap:wrap}
  nav button{flex-basis:100%}
  header,.row,.session{flex-wrap:wrap}
  .session{display:flex}
  .hero strong{font-size:29px}
}

ha-card{display:block;background:var(--paper);overflow-wrap:anywhere}

header{margin:0 0 16px}
header img{border-radius:10px;width:34px;height:34px}

footer{margin-bottom:0}
.row b{text-align:right}
.hero{min-width:0}

.bars{overflow-x:auto;gap:6px;padding:0 6px}

.bars button{min-width:56px;flex:1 0 56px}

.bars button:hover i,.bars [aria-pressed=true] i{transform:none}


details[open] .symbol{transform:rotate(45deg)}

@container(max-width:340px){nav button{font-size:12px;padding:10px 2px}
.heading{flex-wrap:wrap}
select{max-width:100%}
.hero .row{flex-wrap:wrap}
}

`;
const logo = "data:image/png;base64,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";
const paths={
Dashboard:'M3 3h7v8H3z M14 3h7v5h-7z M3 15h7v6H3z M14 12h7v9h-7z',
Stats:'M4 20V10h3v10z M11 20V4h3v16z M18 20V7h3v13z',
History:'M3 11a9 9 0 1 1 2 7 M3 4v7h6 M12 7v5l4 2',
moon:'M20 15A9 9 0 0 1 9 3a9 9 0 1 0 11 12Z',
sun:'M7 12a5 5 0 1 1 10 0a5 5 0 1 1-10 0 M12 2v2 M12 20v2 M2 12h2 M20 12h2 M5 5l1 1 M18 18l1 1 M5 19l1-1 M18 6l1-1',
settings:'M3 7h4m4 0h10M3 17h10m4 0h4 M7 4h4v6H7z M13 14h4v6h-4z',
power:'M14 2 4 14h7l-1 8 10-13h-7z',
plug:'M8 3v5m8-5v5M5 8h14v3a7 7 0 0 1-14 0zM12 18v4',
cost:'M17 6c-2-3-10-3-10 2s10 3 10 8-8 5-11 2M12 2v20',
plus:'M5 12h14M12 5v14',minus:'M5 12h14'
};
const icon=k=>'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="'+paths[k]+'"/></svg>';
const select=(id,opts,val,label)=>'<select id="'+id+'" aria-label="'+label+'">'+opts.map(x=>'<option '+(x===val?'selected':'')+'>'+x+'</option>').join('')+'</select>';
const tile=(label,val,note,i)=>'<div class="tile"><span>'+(i?icon(i):'')+label+'</span><strong>'+val+'</strong><small>'+note+'</small></div>';
const row=(k,v)=>'<div class="row"><span>'+k+'</span><b>'+v+'</b></div>';

const periods = {week:'Week', last_30_days:'Last 30 days', month:'Month', year:'Year', lifetime:'Lifetime'};
const tabs = ['Dashboard','Stats','History'];
const escape = value => String(value ?? '').replace(/[&<>"']/g, c =>
  ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'})[c]);
const num = (n, suffix='', digits=2) => Number.isFinite(n) ? n.toFixed(digits)+suffix : '—';
function money(c, digits=2) {
  if (!Number.isFinite(c?.amount) || !/^[A-Z]{3}$/.test(c.currency)) return '—';
  return new Intl.NumberFormat(undefined, {style:'currency', currency:c.currency,
    minimumFractionDigits:digits, maximumFractionDigits:digits}).format(c.amount);
}
function duration(seconds) {
  if (!Number.isFinite(seconds)) return '—';
  const t = Math.round(seconds);
  return Math.floor(t/3600)+'h '+Math.floor(t%3600/60)+'m '+t%60+'s';
}
const gain = e => e.vehicle?.soc_gained_pp;
const soc = e => [e.vehicle?.start_soc, e.vehicle?.end_soc].map(n=>num(n,'%',1)).join(' → ');
const estimated = e => e.cost ? money(e.cost)+' est.' : 'Unpriced';

class ChargeBuddyCard extends HTMLElement {
  static getStubConfig() { return {period:'month'}; }
  getGridOptions() { return {columns:'full', rows:'auto'}; }
  getCardSize() { return 12; }

  constructor() {
    super();
    const root = this.attachShadow({mode:'open'});
    root.addEventListener('change', ({target}) => {
      if (target.id==='period') {
        this.period = Object.keys(periods).find(k=>periods[k]===target.value);
        this.selected = null;
        this.open.clear();
      } else if (target.id==='metric') this.metric=target.value;
      this.render();
    });
    root.addEventListener('toggle', ({target}) => {
      if (target.tagName!=='DETAILS' || !root.contains(target)) return;
      const event=this.list[target.dataset.index];
      if (event) this.open[target.open?'add':'delete'](event.event_id);
    }, true);
    root.addEventListener('click', ({target}) => {
      const b=target.closest('button');
      if (!b) return;
      const {tab,bar,detail}=b.dataset;
      if (tab) this.tab=tab;
      if (bar!=null) this.selected=this.list[bar].event_id;
      if (detail!=null) {
        this.tab='History';
        this.open.add(this.list[detail].event_id);
      }
      this.render();
      if (detail!=null) {
        const summary=root.querySelector('details[data-index="'+detail+'"] summary');
        summary.focus({preventScroll:true});
        summary.scrollIntoView({block:'nearest'});
      }
    });
  }

  setConfig(config) {
    this.period=config.period ?? 'month';
    if (typeof this.period!=='string' || !Object.hasOwn(periods,this.period)) throw Error('Unknown ChargeBuddy period');
    this.overrides=config.entities??{};
    this.registry=null;
    this.candidates=null;
    this.cardTitle=config.title;
    this.tab='Dashboard';
    this.metric='Energy';
    this.open=new Set();
    this.selected=null;
    this.refs=null;
    if (this._hass) this.hass=this._hass;
  }

  resolveSensors(hass) {
    const keys=['charging_history','last_sync',...Object.keys(periods)];
    const group=id=>this.registry[id].device_id || this.registry[id].config_entry_id;
    const groups=new Set(this.candidates.map(group));
    const chosen=new Set(keys.map(k=>this.overrides[k]).filter(id=>this.candidates.includes(id)).map(group));
    this.ids={};
    this.problem=null;
    if (chosen.size>1 || (!chosen.size && groups.size>1)) {
      this.problem='Multiple chargers detected. Set entities.charging_history to the history sensor for one charger.';
      return;
    }
    const device=chosen.size?[...chosen][0]:[...groups][0];
    const sensors=this.candidates.filter(id=>group(id)===device);
    for (const key of keys) {
      const name=Object.hasOwn(periods,key)?'statistics_'+key:key;
      const fallback='sensor.chargebuddy_'+name;
      if (this.overrides[key]) {
        this.ids[key]=this.overrides[key];
        continue;
      }
      // A registry ID can change. Match the integration's stable attributes first.
      const matches=sensors.filter(id=>{
        const a=hass.states[id]?.attributes;
        if (this.registry[id].translation_key===name) return true;
        if (key==='charging_history') return Array.isArray(a?.events);
        if (key==='last_sync') return typeof a?.status==='string';
        return a?.period===key && Number.isInteger(a.count);
      });
      if (matches.length===1) this.ids[key]=matches[0];
      else if (!sensors.length || sensors.includes(fallback)) this.ids[key]=fallback;
    }
  }

  set hass(hass) {
    this._hass=hass;
    if (!this.overrides) return;
    const registry=hass.entities??null;
    if (this.registry!==registry || !this.candidates) {
      this.registry=registry;
      this.candidates=Object.keys(registry??{}).filter(id=>
        id.startsWith('sensor.') && registry[id].platform==='chargebuddy_companion');
    }
    this.resolveSensors(hass);
    const refs=[this.problem,...Object.values(this.ids).map(id=>hass.states[id]),hass.themes?.darkMode,
      hass.config.time_zone,hass.locale?.language];
    if (this.refs && refs.every((v,i)=>v===this.refs[i])) return;
    this.refs=refs;
    this.render();
  }

  date(stamp, style='full') {
    if (!stamp || !Number.isFinite(Date.parse(stamp))) return '—';
    const opts={month:'short',day:'numeric'};
    if (style==='full') Object.assign(opts,{year:'numeric',hour:'numeric',minute:'2-digit'});
    if (style==='time') return new Date(stamp).toLocaleTimeString(this._hass.locale?.language,
      {hour:'numeric',minute:'2-digit',timeZone:this._hass.config.time_zone});
    return new Date(stamp).toLocaleString(this._hass.locale?.language,
      {...opts,timeZone:this._hass.config.time_zone});
  }

  hero(e) {
    const v=e.vehicle;
    let battery='';
    if (Number.isFinite(v?.start_soc) && Number.isFinite(v.end_soc)) {
      const segments=Array.from({length:40},(_,i)=>'<i class="'+
        (i*2.5<v.start_soc?'base':i*2.5<v.end_soc?'add':'')+'"></i>').join('');
      battery='<div><div class="row"><b>'+soc(e)+'</b><b>'+num(gain(e),' pp',1)+'</b></div>'+
        '<div class="battery" aria-hidden="true">'+segments+'</div><small>Battery level · '+
        escape(v.start_soc_quality)+' start</small></div>';
    }
    return '<div class="hero"><div class="row"><h2>'+icon('plug')+
      ' Last charge</h2><button data-detail="0">'+this.date(e.start,'day')+' ↗</button></div>'+
      '<div><strong>'+num(e.energy_kwh)+' <span>kWh</span></strong><small>'+
      this.date(e.start,'time')+' – '+this.date(e.end,'time')+' · '+duration(e.duration_seconds)+
      '</small></div>'+battery+'<div class="row"><b>'+estimated(e)+
      '</b><button data-detail="0">View details →</button></div></div>';
  }

  chart() {
    const list=this.list;
    if (!list.length) return '';
    const metrics={Energy:['kWh',e=>e.energy_kwh],Duration:['hours',e=>e.duration_seconds/3600]};
    const currencies=new Set(list.filter(e=>e.cost).map(e=>e.cost.currency));
    if (currencies.size===1) metrics.Cost=[escape([...currencies][0]),e=>e.cost?.amount];
    if (list.some(e=>Number.isFinite(gain(e)))) metrics['SoC gained']=['points',gain];
    if (!metrics[this.metric]) this.metric='Energy';
    const [unit,read]=metrics[this.metric];
    const max=Math.max(0.001,...list.map(e=>Math.abs(read(e)??0)));
    const idx=Math.max(0,list.findIndex(e=>e.event_id===this.selected));
    const e=list[idx];
    const bars=list.map((x,i)=>{
      const value=read(x);
      const h=Number.isFinite(value)?Math.max(1,108*Math.abs(value)/max):0;
      const color=value<0?'#df8740':this.metric==='Energy'?'var(--green)':'var(--bar)';
      return '<button data-bar="'+i+'" aria-pressed="'+(i===idx)+'" aria-label="'+
        escape(this.date(x.start)+' · '+num(value)+' '+unit)+'"><b>'+num(value,'',1)+
        '</b><i style="height:'+h+'px;background:'+color+'"></i>'+this.date(x.start,'day')+'</button>';
    }).reverse().join('');
    return '<div class="panel"><div class="row"><h2>Per charge</h2>'+
      select('metric',Object.keys(metrics),this.metric,'Chart metric')+'</div><p class="sub">'+unit+
      '</p><div class="bars">'+bars+'</div><div class="row chartnote"><div><b>'+
      this.date(e.start)+'</b><br>'+num(read(e))+' '+unit+(this.metric==='Cost'?'':' · '+estimated(e))+
      '</div><button class="link" data-detail="'+idx+'">Details →</button></div></div>';
  }

  history() {
    return this.list.map((e,i)=>{
      const v=e.vehicle;
      return '<details data-index="'+i+'" '+(this.open.has(e.event_id)?'open':'')+
        '><summary class="session"><span class="symbol">'+icon('plus')+'</span><div><strong>'+
        this.date(e.start,'day')+' · '+this.date(e.start,'time')+'</strong><small>'+
        (v && (v.start_soc!=null || v.end_soc!=null)?soc(e)+' · ':'')+duration(e.duration_seconds)+
        '</small></div><div class="end"><strong>'+num(e.energy_kwh)+' kWh</strong><small>'+
        estimated(e)+'</small></div></summary><div class="data">'+row('Started',this.date(e.start))+
        row('Ended',this.date(e.end))+row('Average power',num(3600*e.energy_kwh/e.duration_seconds,' kW'))+
        (gain(e)!=null?row('Battery gain',num(gain(e),' points',1)):'')+
        (v?.distance_between!=null?row('Distance between charges',num(v.distance_between,' '+escape(v.distance_unit))):'')+
        (v?.start_soc_quality?row('Starting SoC match',escape(v.start_soc_quality)):'')+
        (v?.end_soc_quality?row('Ending SoC match',escape(v.end_soc_quality)):'')+'</div></details>';
    }).join('');
  }

  body(a) {
    const costs=a.costs??[];
    const c=costs.length===1?costs[0]:null;
    const price=key=>c?money({amount:c[key],currency:c.currency},key==='per_kwh'?3:2):'—';
    const coverage=a.unpriced_count?escape(a.unpriced_count)+' unpriced':'Estimated';
    const partial=this.list.length<a.count?'<p class="sub">Recent sessions shown: '+this.list.length+
      ' of '+a.count+'. Totals cover the full imported period.</p>':'';
    if (this.tab==='History') return partial+this.history();
    const breakdown=costs.length>1?'<div class="data">'+costs.map(x=>
      row(escape(x.currency)+' · '+escape(x.count)+' priced',money(x))).join('')+'</div>':'';
    if (this.tab==='Dashboard') {
      return '<div class="split">'+(this.list.length?this.hero(this.list[0]):'<p>Recent history unavailable</p>')+
        '<div class="tiles">'+tile('Sessions',a.count,periods[this.period],'plug')+
        tile('Energy',num(a.energy_kwh),'kWh delivered','power')+
        tile(a.unpriced_count?'Priced cost':'Total cost',costs.length>1?'Mixed':money(c),coverage,'cost')+
        tile('Avg cost',price('per_kwh'),'per priced kWh','Stats')+'</div></div>'+breakdown+partial+this.chart();
    }
    const f=a.efficiency;
    const unit=' '+escape(f?.unit);
    const distance=f?.intervals?num(f.distance/f.intervals,unit):'—';
    const averages=['start_soc','end_soc'].map(key=>{
      const values=this.list.map(e=>e.vehicle?.[key]).filter(Number.isFinite);
      return values.length?row('Avg '+(key==='start_soc'?'start':'finish')+' · '+values.length+' readings',
        num(values.reduce((x,y)=>x+y,0)/values.length,'%',1)):'';
    }).join('');
    return '<div class="tiles">'+tile('Avg session',price('per_session'),'Per priced charge')+
      tile('Avg energy',num(a.average_energy_kwh,' kWh'),'Per charge')+
      tile('Avg power',num(a.average_power_kw,' kW'),'Across active time')+
      tile('Avg distance',distance,escape(f?.intervals??0)+' usable intervals')+'</div>'+breakdown+
      '<div class="data">'+row('Total charging time',duration(a.duration_seconds))+
      (f?.intervals?row('Charger efficiency',num(f.distance_per_kwh,unit+'/kWh')):'')+
      (f?.battery_intervals?row('Battery estimate',num(f.battery_distance_per_kwh,unit+'/kWh')):'')+
      (f?.charge_cycles!=null?row('Equivalent cycles',num(f.charge_cycles)):'')+
      (f?.suspected_away_intervals!=null?row('Suspected away intervals',escape(f.suspected_away_intervals)):'')+
      '</div>'+partial+this.chart()+(averages?'<div class="data">'+averages+'</div>':'');
  }

  render() {
    const root=this.shadowRoot;
    const hass=this._hass;
    const state=key=>this.ids[key]?hass.states[this.ids[key]]:undefined;
    const report=state(this.period);
    const a=report?.attributes;
    const history=state('charging_history');
    const events=history?.state==='unavailable'?[]:history?.attributes.events;
    const start=a?.period_start?Date.parse(a.period_start):-Infinity;
    this.list=Array.isArray(events)?events.filter(e=>Date.parse(e.start)>=start &&
      Number.isFinite(e.energy_kwh) && Number.isFinite(e.duration_seconds)):[];

    let content;
    if (this.problem) {
      content='<div class="empty">'+this.problem+'</div>';
    } else if (!report) {
      content='<div class="empty"><b>Unavailable &#183; Sensor not found</b><p>'+
        escape(this.ids[this.period] || periods[this.period]+' statistics')+
        '</p><p>Check the installed integration version and entity IDs.</p></div>';
    } else if (report.state==='unavailable') {
      content='<div class="empty">Unavailable &#183; '+escape(this.ids[this.period])+
        '<p>Check the ChargeBuddy integration in Devices &amp; services.</p></div>';
    } else if (!Number.isInteger(a.count) || a.period!==this.period) {
      content='<div class="empty">Waiting for charging statistics</div>';
    } else if (!a.count) {
      content='<div class="empty"><h2>No charges in this period</h2><p>Sessions count on their start date.</p></div>';
    } else content=this.body(a);

    const sync=state('last_sync');
    const status=sync?.state==='unavailable'?'unavailable':String(sync?.attributes.status??'');
    const active=root.activeElement;
    const oldBars=root.querySelector('.bars');
    const scroll=oldBars && oldBars.scrollWidth-oldBars.clientWidth-oldBars.scrollLeft>1
      ?oldBars.scrollLeft:null;
    const focus=active?.tagName==='SUMMARY'?'details[data-index="'+active.parentElement.dataset.index+'"] summary':
      active?.id?'#'+active.id:active?.dataset.bar!=null?'[data-bar="'+active.dataset.bar+'"]':
      active?.dataset.tab?'[data-tab="'+active.dataset.tab+'"]':null;
    root.innerHTML='<style>'+styles+'</style><ha-card class="'+(hass.themes?.darkMode?'dark':'')+
      '"><article><header><div class="flex"><img alt="" src="'+logo+'"><b>ChargeBuddy</b></div>'+
      '<small>'+escape(this.cardTitle||a?.vehicle_name||'EV charger')+'</small></header><nav>'+
      tabs.map(t=>'<button data-tab="'+t+'" aria-pressed="'+(this.tab===t)+'">'+icon(t)+t+'</button>').join('')+
      '</nav><div class="row heading"><h1>'+this.tab+'</h1>'+
      select('period',Object.values(periods),periods[this.period],'Reporting period')+'</div>'+
      content+'<footer>Last sync · '+this.date(sync?.state)+
      (status && status!=='success'?' · '+escape(status.replaceAll('_',' ')):'')+'</footer></article></ha-card>';
    const bars=root.querySelector('.bars');
    if (bars) bars.scrollLeft=scroll??bars.scrollWidth;
    if (focus) root.querySelector(focus)?.focus({preventScroll:true});
  }
}

if (!customElements.get('chargebuddy-card')) {
  customElements.define('chargebuddy-card',ChargeBuddyCard);
  window.customCards ??= [];
  window.customCards.push({type:'chargebuddy-card',name:'ChargeBuddy',description:'Charging dashboard, statistics and history'});
}
