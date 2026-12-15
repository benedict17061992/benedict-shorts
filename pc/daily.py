"""Brasília daily preparation. Only autotrial.Queue.publish may publish."""
import datetime as dt


def today(now, slot, zone):
    local=dt.datetime.fromtimestamp(now,zone)
    return local.hour>=7 and local.date()==dt.datetime.fromtimestamp(slot,zone).date()


def select(queue,now,times,zone):
    """Called under the queue lock while the earliest Trial is ready."""
    d=queue.data
    first=d['job']
    if first['slot']-now<1200 or not today(now,first['slot'],zone):return
    later=d.setdefault('later',[])
    day=dt.datetime.fromtimestamp(now,zone).date()
    for hm in times:
        slot=dt.datetime.combine(day,dt.time.fromisoformat(hm),zone).timestamp()
        if slot<=first['slot']:continue
        job=next((j for j in later if j['slot']==slot),None)
        if job:
            if job['phase']=='ready':continue
            return job
        if not queue.stock():return
        job=dict(queue.stock().pop(0),slot=slot,phase='upload')
        later.append(job)
        queue.save()
        return job


def promote(queue,slot):
    later=queue.data.get('later',[])
    for item in list(later):
        if item['slot']<slot:
            queue.park(item,'Horário anterior encerrado')
            later.remove(item)
            queue.save()
        elif item['slot']==slot:
            later.remove(item)
            queue.data['job']=item
            queue.save()
            return item


def summary(data,stamp):
    jobs=([data['job']] if data.get('job') else [])+data.get('later',[])
    return [dict(gid=j['gid'],label=j['label'],time=stamp(j['slot']),ready=j['phase']=='ready')
            for j in jobs if j.get('slot') and j.get('gid')]
