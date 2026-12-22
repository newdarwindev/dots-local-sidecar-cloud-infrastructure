-- Compact, live view of the Strix collector's published repository table.
-- Treat incoming captions as inert text, never as Conky markup or Lua.
require 'cairo'
require 'cairo_xlib'
local path = os.getenv('XDG_RUNTIME_DIR') .. '/conky-repos.tsv'
local bg, panel, rule = '0e1725', '131f30', '24374d'
local ink, muted, mint, blue, gold = 'eff6ff', 'a8bbd1', '60e1bc', '77caff', 'ffd079'
local ctx, ext

local function color(hex)
    cairo_set_source_rgb(ctx,tonumber(hex:sub(1,2),16)/255,
        tonumber(hex:sub(3,4),16)/255,tonumber(hex:sub(5,6),16)/255)
end

local function box(x,y,w,h,hex)
    color(hex)
    cairo_rectangle(ctx,x,y,w,h)
    cairo_fill(ctx)
end

local function label(x,y,s,size,hex,bold,width,right)
    s = tostring(s or '–')
    if not utf8.len(s) then s = '?' end
    cairo_select_font_face(ctx,'Lato',CAIRO_FONT_SLANT_NORMAL,
        bold and CAIRO_FONT_WEIGHT_BOLD or CAIRO_FONT_WEIGHT_NORMAL)
    cairo_set_font_size(ctx,size)
    cairo_text_extents(ctx,s,ext)
    if width and ext.x_advance > width then
        local lo,hi = 0,utf8.len(s)
        while lo < hi do
            local mid = (lo+hi+1)//2
            cairo_text_extents(ctx,s:sub(1,utf8.offset(s,mid+1)-1)..'…',ext)
            if ext.x_advance<=width then lo=mid else hi=mid-1 end
        end
        s=s:sub(1,utf8.offset(s,lo+1)-1)..'…'
        cairo_text_extents(ctx,s,ext)
    end
    color(hex)
    cairo_move_to(ctx,math.floor(x-(right and ext.x_advance or 0)+0.5),math.floor(y+0.5))
    cairo_show_text(ctx,s)
end

local function repo_name(x,base,s,font,tone,width,stride)
    cairo_select_font_face(ctx,'Lato',CAIRO_FONT_SLANT_NORMAL,CAIRO_FONT_WEIGHT_BOLD)
    cairo_set_font_size(ctx,font)
    cairo_text_extents(ctx,s,ext)
    if ext.x_advance<=width or stride<22 or not s:match('^[%w.%s_?%-]+$') then
        label(x,base,s,font,tone,true,width)
        return
    end
    local size=math.min(11.75,(stride-1)/2)
    cairo_set_font_size(ctx,size)
    local cut,previous
    for i=1,#s do
        cairo_text_extents(ctx,s:sub(1,i),ext)
        if ext.x_advance>width then cut=previous or i-1; break end
        if s:sub(i,i):match('[-_. ]') then previous=i end
    end
    if cut then
        label(x,base-6,s:sub(1,cut),size,tone,true,width)
        label(x,base+6,s:sub(cut+1),size,tone,true,width)
    else
        label(x,base,s,size,tone,true,width)
    end
end

local function inventory()
    local rows,band,summary,stamp={}, {}, {}, 0
    local f=io.open(path,'r')
    if not f then return rows,summary,stamp end
    local titles={}
    for line in f:lines() do
        local tick=line:match('^stamp\t([%d%.]+)')
        if tick then stamp=tonumber(tick) or 0 end
        local hex,x,y,value=line:match('^text\t(%x+)\t(%d+)\t([%d%.]+)\t[^\t]*\t[^\t]*\t(.*)$')
        if x then
            x,y=tonumber(x),tonumber(y)
            if y==28 then titles[x]=value
            elseif y==54 and titles[x] then summary[titles[x]]=value
            elseif x==1355 and y==30 then summary.health=value
            elseif y>108 then
                if x==46 then
                    local entry={name=value,tone=hex}
                    rows[#rows+1]=entry
                    band[y]=entry
                elseif band[y] then
                    if x==468 or x==478 then band[y].pr=value end
                    if x==349 then band[y].push=value end
                end
            end
        end
    end
    f:close()
    return rows,summary,stamp
end

local function merge_rows(w,h,summary,fresh)
    if w<304 or h<345 then return false end
    local file=io.open(os.getenv('XDG_RUNTIME_DIR')..'/lima-strix/merges.tsv','r')
    if not file then return false end
    local pulls,repos,meta={},{},{}
    for line in file:lines() do
        local r={}
        for item in line:gmatch('[^\t]+') do r[#r+1]=item end
        local kind=table.remove(r,1)
        if kind=='pr' then pulls[#pulls+1]=r
        elseif kind=='repo' then repos[#repos+1]=r
        elseif kind=='summary' then meta=r end
    end
    file:close()
    if not meta[1] or #pulls+#repos==0 then return false end
    local function pos(x) return math.floor(w*x/328+.5) end
    local function cell(x,y,s,width,tone,strong,right,size)
        label(pos(x),y,s,size or 10.75,tone or ink,strong,pos(width),right)
    end
    local red='ff899b'
    local head='1b3149'
    local facet='c6dbf3'
    local a=tonumber(meta[4]) or -1
    local b=tonumber(meta[5]) or -1
    local recent=fresh and a>=0 and b>=0 and b<=600 and #pulls==tonumber(meta[2])
    local when=recent and (a<60 and (a..'s') or (math.floor(a/60)..'m')) or 'Check'
    box(0,0,w,h,bg)
    box(0,0,w,2,blue)
    cell(6,16,'Repositories '..meta[1],109,ink,true,false,14)
    cell(120,16,meta[2]..' PRs',42,gold,true,false,12)
    cell(166,16,meta[3]..' draft',39,muted,true,false,11)
    cell(209,16,(summary.RUNNING or '?')..' run  '..(summary.QUEUED or '?')..' queued',83,blue,true,false,11)
    cell(323,16,when,32,recent and mint or gold,true,true,10.5)

    -- Keep every current open head visible, with other repositories below.
    -- A larger inventory pages in equal batches without shrinking the type.
    local cap=math.max(1,math.floor((h-49)/11.05))
    local count=math.max(1,#pulls+#repos)
    local step=math.min(17,(h-49)/math.min(cap,count))
    local pages=math.ceil(count/cap)
    local page=math.floor(os.time()/14)%pages
    local y=21
    local function idxWithin(i) return i>page*cap and i<=(page+1)*cap end
    local first=true
    for i,r in ipairs(pulls) do
        if idxWithin(i) then
            if first then
                box(0,y,w,14,head)
                local cy=y+10.5
                cell(5,cy,'Repo',54,facet,true)
                cell(83,cy,'PR',23,facet,true,true)
                cell(89,cy,'Merge',44,facet,true)
                cell(137,cy,'P/F/W',44,facet,true,false,10.5)
                cell(182,cy,'Rev',21,facet,true)
                cell(219,cy,'Th',15,facet,true,true)
                cell(245,cy,'Files',24,facet,true,true)
                cell(250,cy,'Head',47,facet,true)
                cell(323,cy,'Age',23,facet,true,true)
                y=y+14
                first=false
            end
            local name,pr,gate,ci,review,threads,files,sha,age=table.unpack(r)
            local cy=y+step*.5+3.7
            local ok,fail,wait=ci:match('^(%d+)/(%d+)/(%d+)')
            local checks=(ci=='Fail' or ci=='Error' or (tonumber(fail) or 0)>0) and red
                or (ok and tonumber(ok)>0 and wait=='0' and not ci:find('%*')) and mint or gold
            local state=({Conflict=red,Unstable=red,Behind=gold,Blocked=gold,
                          Draft=muted,Clean=blue})[gate] or muted
            if i%2==0 then box(0,y,w,step,'142439') end
            box(0,y+.5,2,step-1,checks)
            cell(5,cy,name,57,ink,true)
            cell(83,cy,pr,22,blue,true,true)
            cell(89,cy,gate,46,state,true)
            cell(137,cy,ci,44,checks,true)
            cell(182,cy,review,21,review=='OK' and mint or review=='–' and muted or gold,true)
            cell(219,cy,threads,16,threads=='0' and muted or gold,false,true)
            cell(245,cy,files,24,facet,false,true)
            cell(250,cy,sha,49,'c7baff',false,false,10.5)
            cell(323,cy,age,23,muted,false,true)
            y=y+step
        end
    end
    local missing=false
    for _,r in ipairs(repos) do if r[7]~='0' then missing=true end end
    first=true
    for i,r in ipairs(repos) do
        if idxWithin(i+#pulls) then
            if first then
                box(0,y,w,14,head)
                local cy=y+10.5
                local caption=(missing and 'Other repositories' or 'No open PRs')..(pages>1 and ('  '..(page+1)..'/'..pages) or '')
                cell(5,cy,caption,144,facet,true)
                cell(173,cy,'Push',25,facet,true,true)
                cell(178,cy,'Tip',43,facet,true)
                cell(224,cy,'Run',30,facet,true)
                cell(276,cy,'Age',21,facet,true,true)
                cell(302,cy,missing and 'PRs' or 'Jobs',24,facet,true,true)
                cell(323,cy,'Iss',19,facet,true,true)
                y=y+14
                first=false
            end
            if i%2==0 then box(0,y,w,step,'132133') end
            local name,age,sha,run,jobs,issues,pr,run_age=table.unpack(r)
            local cy=y+step*.5+3.7
            local tone=({Pass=mint,Fail=red,Timeout=red,Cancel=gold,Run=blue,Queue=gold})[run] or muted
            local short=name:gsub('^dots%-local%-sidecar%-cloud%-infrastructure$','dots-local-sidecar-infra')
            short=short:gsub('^custom%-estimated%-thread%-cost$','custom-est-thread-cost')
            cell(5,cy,short,145,ink,true,false,10.5)
            cell(173,cy,age,23,muted,false,true)
            cell(178,cy,sha,44,'c7baff',false,false,10.5)
            cell(224,cy,run,32,tone,true)
            cell(276,cy,run_age,21,muted,false,true)
            local n=missing and pr or jobs
            cell(302,cy,n,22,n=='0' and muted or gold,false,true)
            cell(323,cy,issues,20,issues=='0' and muted or blue,false,true)
            y=y+step
        end
    end
    return true
end

local function draw(w,h)
    local rows,summary,stamp=inventory()
    local now=os.time()
    local age=math.max(0,math.floor(now-stamp))
    local live=age<=20
    local health=live and (summary.health or 'Live') or
        (stamp>0 and ('Stale · '..age..'s') or 'Waiting for data')
    local good=live and (health:match('Up to date') or health=='Live')
    if merge_rows(w,h,summary,good) then return end
    box(0,0,w,h,bg)
    box(0,0,w,3,blue)
    label(13,29,'Repositories',19,ink,true)
    label(w-12,28,health,12,good and mint or gold,true,math.max(55,w-145),true)
    if #rows==0 then
        label(14,62,'Waiting for repository inventory',13,muted,false,w-28)
        return
    end
    -- At the Lima aspect ratio the list fits in a single unpaged column.
    if w>=260 and w<390 and (h-61)/#rows>=13 then
        box(0,37,w,22,panel)
        label(11,53,(summary['OPEN PRs'] or '–')..' PRs',13.5,gold,true,w*.24)
        label(w*.26,53,(summary['ISSUES'] or '–')..' issues',13.5,blue,true,w*.29)
        label(w*.55,53,(summary['ACTIVE JOBS'] or '–')..' jobs',13.5,mint,true,w*.22)
        label(w-11,53,summary.ACTIONS,13.5,ink,true,w*.21,true)
        local stride=math.min(25,(h-61)/#rows)
        local font=math.min(15,stride*.94)
        for i,item in ipairs(rows) do
            local y=59+(i-1)*stride
            if i%2==0 then box(0,y,w,stride,'111e2f') end
            local base=y+stride*.5+font*.35
            label(10,base,('%02d'):format(i),11,'829bb7',false)
            repo_name(32,base,item.name,font,item.tone or ink,w-81,stride)
            local count=tonumber(item.pr)
            local pr=count and (count==0 and '–' or (item.pr..(count==1 and ' PR' or ' PRs'))) or '–'
            label(w-10,base,pr,font-1,(count or 0)>0 and gold or muted,true,42,true)
        end
        return
    end
    local metrics={{'OPEN PRs',gold},{'ISSUES',blue},{'ACTIVE JOBS',mint},{'ACTIONS',ink}}
    local n=w>=360 and 4 or 3
    local step=(w-12)/n
    for i=1,n do
        local key,tone=table.unpack(metrics[i])
        local x=13+(i-1)*step
        label(x,53,key,10.5,muted,true,step-9)
        label(x,74,summary[key],18,tone,true,step-8)
    end
    local cols=w>=390 and 2 or 1
    local capacity=math.max(1,math.floor((h-126)/17))
    local pages=math.ceil(#rows/(cols*capacity))
    local count=math.ceil(#rows/(cols*pages))
    local page=math.floor(now/12)%pages
    local cell=math.floor(w/cols)
    local stride=math.min(30,(h-126)/count)
    local font=math.min(14,math.max(11.5,stride*0.61),cell/16)
    box(0,84,w,22,panel)
    for col=0,cols-1 do
        local left=col*cell
        local edge=left+cell-11
        local wide=cell>=315
        local pr=edge-(wide and 87 or 0)
        label(left+10,99,'BY LAST PUSH',10.5,muted,true)
        label(pr,99,'PRs',10.5,muted,true,32,true)
        if wide then label(edge,99,'PUSHED',10.5,muted,true,75,true) end
        for i=1,count do
            local pos=page*count*cols+col*count+i
            local item=rows[pos]
            if not item then break end
            local y=106+(i-1)*stride
            if i%2==0 then box(left,y,cell,stride,'111e2f') end
            local base=y+stride*0.5+font*0.34
            label(left+9,base,('%02d'):format(pos),11,'829bb7',false)
            repo_name(left+29,base,item.name,font,item.tone or ink,pr-left-53,stride)
            label(pr,base,item.pr,font,(tonumber(item.pr) or 0)>0 and gold or muted,true,24,true)
            if wide then label(edge,base,item.push,12,muted,false,80,true) end
        end
        if col>0 then box(left,84,1,h-103,rule) end
    end
    box(0,h-20,w,20,panel)
    label(11,h-6,#rows..' repositories'..(pages>1 and ('   ·   '..(page+1)..'/'..pages) or ''),11,muted)
    label(w-11,h-6,stamp>0 and ('Sample  '..os.date('%H:%M:%S',math.floor(stamp))) or 'Waiting',11,muted,false,125,true)
end

local function runner_data()
    local data, colors, stamp = {}, {}, 0
    local file = io.open(os.getenv('XDG_RUNTIME_DIR')..'/conky-clock.tsv','r')
    if not file then return data,colors,stamp end
    for line in file:lines() do
        local tick=line:match('^stamp\t([%d%.]+)')
        if tick then stamp=tonumber(tick) or 0 end
        local kind,hex,x,y,caption=line:match('^(%a+)\t(%x+)\t(%d+)\t([%d%.]+)\t[^\t]*\t?[^\t]*\t?(.*)$')
        x,y=tonumber(x),tonumber(y)
        if kind=='text' and y and y>=120 and y<=768 then
            data[y]=data[y] or {}
            colors[y]=colors[y] or {}
            data[y][x]=caption
            colors[y][x]=hex
        elseif kind=='dot' and x==20 and y>250 then
            colors[y+4]=colors[y+4] or {}
            colors[y+4].dot=hex
        end
    end
    file:close()
    return data,colors,stamp
end

local red='ff899b'

local function storage(w,y,h,row,shade)
    local mounts={}
    for line=596,686,18 do
        local r=row(line)
        if r[16] then mounts[r[16]]={r[152],r[193]} end
        if r[261] then mounts[r[261]]={r[397],r[438]} end
    end
    local res=(row(206)[16] or ''):match('reserve ([%d.]+)')
    local pool,meta=(row(577)[492] or ''):match('([%d.]+%%) data.-([%d.]+%%) metadata')
    local swap=(row(686)[492] or ''):match('([%d.]+[GMT]) swap on')
    box(0,y,w,15,'1b3149')
    label(5,y+11,'Storage',11.5,ink,true)
    label(51,y+11,'Free / used',10.5,'c6dbf3',true,57)
    label(114,y+11,'Pool '..(pool or '?')..'  Meta '..(meta or '?'),10.5,blue,true,w-246)
    label(w-128,y+11,res and ('/ min '..res..'G') or 'Root',10.5,
        res and shade(206,16,gold) or muted,true,67)
    label(w-5,y+11,'Swap '..(swap or '–'),10.5,'c6dbf3',true,62,true)
    local items={{'/','Root'},{'Builds'},{'Fleet'},{'stean-deck','Stean Deck'},
                 {'Docker'},{'Kubernetes'}}
    local stride=(h-15)/2
    for i,item in ipairs(items) do
        local x=math.floor(((i-1)%3)*w/3)
        local right=math.floor(((i-1)%3+1)*w/3)
        local edge=y+15+math.floor((i-1)/3)*stride
        local reading=mounts[item[1]] or {}
        local pct=tonumber((reading[2] or ''):match('[%d.]+'))
        local tone=not pct and muted or pct>=90 and red or pct>=75 and gold or mint
        local cy=edge+stride*.5+3
        if x>0 then box(x,edge,1,stride,rule) end
        label(x+5,cy,item[2] or item[1],10.5,ink,true,right-x-64)
        label(right-32,cy,reading[1],10.5,'d1e0ee',true,30,true)
        label(right-5,cy,reading[2],10.5,tone,true,25,true)
        local length=right-x-10
        local baseline=math.floor(edge+stride)-1
        box(x+5,baseline,length,1,rule)
        if pct then box(x+5,baseline,math.floor(length*math.min(1,pct/100)),1,tone) end
    end
end

local function workload_data()
    local v={vm={},item={},stamp=0}
    local file=io.open(os.getenv('XDG_RUNTIME_DIR')..'/lima-strix/workloads.tsv','r')
    if not file then return v end
    for line in file:lines() do
        local columns={}
        for field in line:gmatch('[^\t]+') do columns[#columns+1]=field end
        local kind=table.remove(columns,1)
        if kind=='vm' or kind=='item' then v[kind][#v[kind]+1]=columns
        elseif kind=='stamp' then v.stamp=tonumber(columns[1]) or 0
        elseif kind=='docker' or kind=='podman' then v[kind]=columns[1] end
    end
    file:close()
    return v
end

local function workloads(w,y,h,row,shade)
    local work=row(376)
    local v=workload_data()
    local stale=os.time()-v.stamp>35
    local ready=(work[492] or 'K8s –'):gsub(' ready','')
    local dock=v.docker or (work[307] or ''):match('(%d+)$') or '–'
    local summary='VMs '..#v.vm..'    Docker '..dock..'    Podman '..(v.podman or '–')
    box(0,y,w,19,panel)
    label(8,y+14,'Workloads',13.25,ink,true)
    label(w*.25,y+14,stale and 'Waiting for fresh data' or summary,11.5,stale and gold or blue,true,w*.55)
    label(w-8,y+14,ready,11.5,shade(376,492,mint),true,w*.20,true)
    local function value(key)
        local n=conky_parse('$'..'{'..key..'}'):match('[%d.]+')
        return n and (n..'%') or '–'
    end
    local function temp(key)
        local source=row(739)[key] or ''
        return (source:match('(%d+°)') or '')..(source:find('HOT') and ' HOT' or '')
    end
    local cpu,gpu=temp(16),temp(176)
    local meters={{'CPU',value('cpu')..' '..cpu,cpu:find('HOT') and red or blue,0,.31},
                  {'RAM',value('memperc'),mint,.31,.18},
                  {'GPU',(row(474)[371] or '–')..' '..gpu,gpu:find('HOT') and red or 'c5baff',.49,.30},
                  {'VRAM',row(474)[491],gold,.79,.21}}
    for _,m in ipairs(meters) do
        local x=m[4]*w
        label(x+6,y+31,m[1],11,m[3]==red and red or muted,true)
        label(x+m[5]*w-6,y+31,m[2],11.5,m[3],true,m[5]*w-34,true)
    end
    local gutter=math.floor(w*.431)
    local n=math.max(1,math.floor((h-34)/12.7))
    local step=(h-34)/n
    local function offset(list,cap)
        local pages=math.max(1,math.ceil(#list/cap))
        return (math.floor(os.time()/9)%pages)*cap
    end
    local vstart=offset(v.vm,math.max(1,n-1))
    local pstart=offset(v.item,n)
    for i=1,n do
        local edge=y+34+(i-1)*step
        local base=edge+.5*step+3.8
        if i%2==1 then box(0,edge,w,step,'132132') end
        local machine=v.vm[vstart+i-1]
        if i==1 then
            label(8,base,'VM',10.75,muted,true)
            label(gutter-51,base,'CPU',10.75,muted,true,34,true)
            label(gutter-6,base,'RSS',10.75,muted,true,40,true)
        elseif machine then
            label(8,base,machine[1],11.5,ink,true,gutter-97)
            label(gutter-51,base,machine[2],11.25,blue,false,36,true)
            label(gutter-6,base,machine[3],11.25,mint,false,42,true)
        elseif i==n-1 then
            label(8,base,'GPU  '..(row(548)[16] or '–'),11,muted,false,gutter-64)
            label(gutter-6,base,row(548)[246],11,gold,false,56,true)
        elseif i==n then
            local proc=(row(768)[16] or ''):gsub('processes','procs'):gsub('%s+',' ')
            label(8,base,proc,11,muted,false,gutter-12)
        end
        local task=v.item[pstart+i]
        if task then
            local tone=task[5]=='ok' and mint or task[5]=='done' and muted or gold
            if task[5]=='done' or task[2]=='Docker' or task[2]=='Podman' or task[2]=='unavailable' then
                label(gutter+7,base,task[1],11.25,ink,true,w-gutter-91)
                label(w-8,base,task[2],11.25,tone,true,82,true)
            else
                label(gutter+7,base,task[1],11.25,ink,true,w-gutter-112)
                label(w-84,base,task[2],11.25,tone,true,29,true)
                label(w-51,base,task[3],11,blue,false,31,true)
                label(w-8,base,task[4],11,mint,false,41,true)
            end
        end
    end
    box(gutter,y+34,1,h-34,rule)
end

local function action_data()
    local a={meta={},job={},done={},error={},warn={}}
    local f=io.open(os.getenv('XDG_RUNTIME_DIR')..'/lima-strix/actions.tsv','r')
    if not f then return a end
    for line in f:lines() do
        local r={}
        for field in line:gmatch('[^\t]+') do r[#r+1]=field end
        local kind=table.remove(r,1)
        if kind=='meta' then a.meta=r
        elseif a[kind] then a[kind][#a[kind]+1]=r end
    end
    f:close()
    return a
end

local function draw_actions(w,h)
    local data,colors,stamp=runner_data()
    local function row(y) return data[y] or {} end
    local function shade(y,x,default) return (colors[y] or {})[x] or default end
    local a=action_data()
    local m=a.meta
    local total=row(247)
    local now=os.time()
    local lag=math.max(now-stamp,now-(tonumber(m[1]) or 0),0)
    local fresh=lag<=55 and now-stamp<=20 and m[12]=='1'
    local function pos(x) return math.floor(x*w/362+.5) end
    local function cell(x,y,s,width,tone,bold,right,size)
        label(pos(x),y,s,size or 10.5,tone or ink,bold,pos(width),right)
    end
    local head,soft,violet='1b3149','c6dbf3','c9b8ff'
    local host_h=h>=455 and 125 or math.max(78,math.floor(h*.25))
    local disks_h=44
    local host_y=h-disks_h-host_h
    box(0,0,w,h,bg)
    box(0,0,w,2,'b7adff')
    if stamp==0 then
        label(10,31,'Waiting for runner and host data',13,gold,true,w-20)
        return
    end
    local raw=row(125)[492] or ''
    local guests=raw:match('(%d+/%d+) CI guests') or '–'
    local running=raw:match('(%d+/%d+) running') or '–'
    local checked=row(220)[16] or ''
    local inventory=checked:match('(%d+/%d+) repos') or '–'
    local registered=checked:match('(%d+) self%-hosted') or '–'
    local overdue=tonumber(m[6]) or 0
    cell(5,15,'Actions runners',95,ink,true,false,12.75)
    cell(105,15,guests..' guests',54,blue,true)
    cell(164,15,running..' run',46,mint,true)
    cell(215,15,(m[5] or '–')..' queued',49,overdue>0 and red or gold,true)
    cell(267,15,overdue..' late',37,overdue>0 and red or muted,true)
    local age=(m[1] and lag<600) and (math.floor(lag)..'s') or 'Stale'
    cell(357,15,fresh and ('Live '..age) or 'Check',50,fresh and mint or gold,true,true)
    local busy=false
    for i=0,3 do
        local item=row(143+i*16)
        if item[67]~='idle' or (item[152] and item[152]~='—' and item[152]~='') then busy=true end
    end
    local y=19
    for i=0,3 do
        local key=143+i*16
        local info=row(key)
        local cols=busy and 1 or 4
        local x=(i%cols)*90
        local top=y+math.floor(i/cols)*13
        local status=info[67] or '–'
        if not busy or i%2==0 then box(pos(x+2),top,pos(360/cols-2),13,panel) end
        cell(x+6,top+10,info[16] or ('Slot '..i),35,violet,true)
        cell(x+45,top+10,status,busy and 64 or 41,status=='idle' and soft or shade(key,67,mint),true)
        if busy then
            cell(110,top+10,info[152],157,ink,true)
            cell(307,top+10,info[415],38,blue,false,true)
            cell(357,top+10,info[492],46,muted,true,true)
        end
    end
    y=y+(busy and 52 or 13)
    cell(5,y+10,registered..' self-hosted',69,soft,true)
    cell(78,y+10,inventory..' checked',78,soft,true)
    cell(160,y+10,'Route '..(m[4] or '?'),52,m[4]=='OK' and mint or gold,true)
    cell(215,y+10,'Q '..(m[2] or '?')..'  Run '..(m[3] or '?'),100,soft,true)
    cell(357,y+10,(row(206)[492] or ''):gsub('GitHub ','GH '),42,muted,true,true)
    y=y+13
    if h>=425 then
        box(0,y,w,13,'132133')
        cell(5,y+10,'Last '..(m[7] or '–')..' jobs',68,soft,true)
        cell(78,y+10,(m[8] or '–')..' passed',57,mint,true)
        cell(139,y+10,(m[9] or '–')..' failed',49,m[9]=='0' and muted or red,true)
        cell(191,y+10,(m[10] or '–')..' skipped',58,muted,true)
        cell(252,y+10,(m[11] or '–')..' cancelled',64,m[11]=='0' and muted or gold,true)
        y=y+13
    end
    local count=math.min(#a.job,4)
    local njobs=math.max(2,count)
    local pages=math.max(1,math.ceil(#a.job/njobs))
    local part=math.floor(now/9)%pages
    if pages>1 then cell(357,y-3,(part+1)..'/'..pages,38,blue,true,true) end
    box(0,y,w,13,head)
    local function headings(cols)
        for _,spec in ipairs(cols) do
            cell(spec[1],y+10,spec[2],spec[3],soft,true,spec[4])
        end
    end
    headings({{5,'Repo',31},{38,'Flow',64},{105,'Job',82},{189,'Ref',33},
              {225,'St',18},{272,'Age',24,true},{357,'Run ID / try',78,true}})
    y=y+13
    for i=1,njobs do
        local entry=a.job[part*njobs+i]
        if not entry and #a.job<=1 then entry=a.done[i-#a.job] end
        if i%2==0 then box(0,y,w,12,'132133') end
        if entry then
            local name,wf,job,branch,status,secs,attempt,id,over=table.unpack(entry)
            local age=tonumber(secs) or -1
            local elapsed=age<0 and '–' or age>=60000 and (math.floor(age/3600)..'h')
                or age>=60 and (math.floor(age/60)..'m') or (age..'s')
            local tone=(over=='1' or status=='Fail') and red
                or (status=='Run' or status=='Pass') and mint or gold
            local cy=y+10
            box(0,y,2,11,tone)
            cell(5,cy,name=='runspindle' and 'root' or name,31,ink,true)
            cell(38,cy,wf,64,blue,true)
            cell(105,cy,job:gsub('^acceptance%-blocked$','accept-blocked'),82,ink,false)
            cell(189,cy,branch,34,violet,true)
            cell(225,cy,status=='Queue' and 'Q' or status,20,tone,true)
            cell(272,cy,elapsed,27,tone,true,true)
            cell(357,cy,id..'/'..attempt,80,soft,false,true)
        else
            cell(5,y+10,i==1 and 'No active or recent jobs in sample' or '',333,muted,false)
        end
        y=y+12
    end

    local height=math.max(0,host_y-y-30)
    local capacity=math.max(1,math.floor(height/11.25))
    local alerts,rotating={},{}
    -- Always pin the errors while a minimum of one warning can still rotate.
    local pin=#a.error+(#a.warn>0 and 1 or 0)<=capacity
    for _,r in ipairs(a.error) do
        local list=pin and alerts or rotating
        list[#list+1]={r,red}
    end
    for _,r in ipairs(a.warn) do rotating[#rotating+1]={r,gold} end
    -- If the upstream summary includes a different kind of alert, retain
    -- its original six rotating entries so new collector signals remain visible.
    local errors=tonumber((total[264] or ''):match('%d+'))
    local warnings=tonumber((total[363] or ''):match('%d+'))
    local unknown=not fresh or not errors or not warnings or warnings~=#a.warn
       or errors~=#a.error+((overdue>0) and 1 or 0)
    if unknown then
        local extra={}
        for i=0,5 do
            local key=266+i*16
            local line=row(key)
            if line[31] then
                local who,what=line[31]:match('^(.-):%s+(.+)$')
                local id=line[492] or ''
                local status=line[350] or (not id:match('^%d+$') and id or '')
                local message=(who or line[31]):gsub('^runspindle%-','')
                extra[#extra+1]={{message,what or '',status,'',line[399] or '','',
                                  id:match('^%d+$') or ''},shade(key,'dot',gold),true}
            end
        end
        for i=#extra,1,-1 do table.insert(rotating,1,extra[i]) end
    end
    local room=math.max(1,capacity-#alerts)
    local np=math.max(1,math.ceil(#rotating/room))
    local page=math.floor(now/11)%np
    for i=1,room do
        local other=rotating[page*room+i]
        if other then alerts[#alerts+1]=other end
    end
    box(0,y,w,17,panel)
    cell(5,y+13,'Actions health',93,ink,true,false,12.75)
    cell(102,y+13,total[264] or '– errors',59,shade(247,264,red),true,false,11)
    cell(165,y+13,total[363] or '– warnings',78,shade(247,363,gold),true,false,11)
    cell(245,y+13,(m[13] or '?')..' repos',54,blue,true)
    cell(357,y+13,(page+1)..'/'..np,56,muted,true,true)
    y=y+17
    box(0,y,w,13,head)
    headings({{5,'Repo / PR',74},{83,'Workflow / branch',96},{181,'Result',42},
              {224,'Via',29},{273,'Age',20,true},{357,'ID / try or SHA',80,true}})
    y=y+13
    local step=math.min(15,height/math.max(1,#alerts))
    if #alerts==0 then cell(6,y+12,fresh and 'No reported issues' or 'Waiting for fresh data',334,muted,true) end
    for i,item in ipairs(alerts) do
        local entry,tone,rawrow=table.unpack(item)
        local name,detail,status,event,elapsed,attempt,id=table.unpack(entry)
        local edge=y+(i-1)*step
        local cy=edge+.5*step+3.65
        if i%2==0 then box(0,edge,w,step,'132337') end
        box(0,edge+.5,2,step-1,tone)
        if rawrow then
            cell(5,cy,name..' '..detail,211,ink,true)
            cell(219,cy,status,68,tone,true)
        else
            cell(5,cy,name,75,ink,true)
            cell(83,cy,detail,96,soft,false)
            cell(181,cy,status=='Disabled' and 'Off' or status,41,tone,true)
            cell(224,cy,event=='Manual' and 'Man' or event,27,blue,false)
            cell(273,cy,elapsed,20,muted,false,true)
            if attempt~='–' and attempt~='' then id=id..'/'..attempt end
        end
        cell(357,cy,id,rawrow and 67 or 80,(event=='PR' or event=='Draft') and violet or soft,false,true)
    end
    workloads(w,host_y,host_h,row,shade)
    storage(w,h-disks_h,disks_h,row,shade)
end

local function paint(render)
    if not conky_window then return end
    local win=conky_window
    local surface=cairo_xlib_surface_create(win.display,win.drawable,win.visual,win.width,win.height)
    ctx=cairo_create(surface)
    ext=cairo_text_extents_t:create()
    tolua.takeownership(ext)
    local ok,err=pcall(render,win.width,win.height)
    cairo_destroy(ctx)
    cairo_surface_destroy(surface)
    if not ok then print('Strix Conky: '..tostring(err)) end
end

function conky_repositories() paint(draw) end
function conky_actions() paint(draw_actions) end
