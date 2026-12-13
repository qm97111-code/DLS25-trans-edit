"""p50 · Đồng bộ đội hình, bảng đội (teams.dat / teamplayerlinks.dat) và chuyển nhượng.

Gộp từ ba module gốc roster_sync, team_data, transfers. Thuần Python, không chạm điện thoại:
mọi hàm nhận/trả bytes hoặc dict.
  - synchronize(profile, previous_manager): giữ thẻ sở hữu, đội hình, vai trò nhất quán.
  - read_tables / swap_lineup / change_formation: đọc và sửa đội hình CLB.
  - move / validate / club_ids / squad_capacity: chuyển nhượng không tốn tiền.
"""
import copy
import struct
import zlib

# ── roster_sync ─────────────────────────────────────────────────────────────

PENDING = 'editor_roster_sync25'


def synchronize(profile, previous_manager):
    """Finalize a prepared profile against the manager snapshot before its edits."""
    data = profile['Prf']
    manager = data['DrT']['Man']
    lineup = manager['LU']
    if (not isinstance(lineup, list) or len(lineup) > 64
            or any(type(pid) is not int or not 0 <= pid < 65535 for pid in lineup)
            or len(set(lineup)) != len(lineup)):
        raise ValueError('Đội hình có ID không hợp lệ, trùng cầu thủ hoặc vượt 64 người.')
    owned = {}
    for card in data['PrPs']['PrPl']:
        pools = card.get('PPt', [])
        if not isinstance(pools, list):
            raise ValueError('Trạng thái thẻ cầu thủ không hợp lệ.')
        if 1 not in pools:
            continue
        pid = card['PID']
        if type(pid) is not int or not 0 <= pid < 65535 or pools.count(1) != 1 or pid in owned:
            raise ValueError('Thẻ sở hữu bị trùng cầu thủ hoặc trùng cờ sở hữu.')
        owned[pid] = card
    if set(lineup) != set(owned):
        raise ValueError('Đội hình và thẻ cầu thủ sở hữu không khớp; chưa ghi thay đổi.')

    starters = lineup[:11]
    fallback = next((pid for pid in starters if owned[pid].get('PGP') != 0),
                    starters[0] if starters else 65535)
    replacements = {pid: starters[i] for i, pid in enumerate(previous_manager['LU'][:11])
                    if i < len(starters)}
    roles = manager.get('Ro')
    updated_roles = []
    if roles is not None:
        if not isinstance(roles, list) or len(roles) != 5 or any(type(pid) is not int for pid in roles):
            raise ValueError('Danh sách vai trò phải có đúng 5 ID cầu thủ.')
        for pid in roles:
            # A role cannot remain on a player moved to the bench or transferred out.
            updated_roles.append(pid if pid in starters or pid == 65535
                                 else replacements.get(pid, fallback))

    registry = data.get('DSPls', {}).get('DSPl', [])
    entries = {}
    for entry in registry:
        pid = entry['PID']
        if pid in entries:
            raise ValueError('Danh sách đăng ký có cầu thủ bị trùng.')
        entries[pid] = entry
    updated_registry = [entries.get(pid, {'PID': pid, 'RPC': 0, 'Fave': False,
                                         'RPl': [{'PID': 65535}, {'PID': 65535}]})
                        for pid in lineup]
    changed = (any(manager.get(key) != previous_manager.get(key) for key in ('LU', 'Frm', 'Phi', 'GKS'))
               or updated_roles != previous_manager.get('Ro', []))
    if roles is not None:
        manager['Ro'] = updated_roles
    data.setdefault('DSPls', {})['DSPl'] = updated_registry
    if changed:
        profile[PENDING] = True


# ── team_data ───────────────────────────────────────────────────────────────

# Native formation-name order in libDLS25.so (.rodata 0xbb6920),
# checked against all eight groups in the game's formation picker.
FORMATION_NAMES = (
    '4-4-2', '4-1-2-1-2', '4-3-1-2', '4-2-3-1', '4-1-4-1', '4-4-1-1',
    '4-3-3', '4-1-2-3', '5-3-2', '5-2-1-2', '3-4-3', '3-2-3-2',
    '5-4-1', '5-2-3', '4-1-3-2', '4-2-2-2', '4-3-2-1', '4-2-1-3',
    '5-2-2-1', '5-1-2-1-1', '3-5-2', '3-1-4-2', '3-5-1-1', '3-4-1-2',
    '3-4-2-1', '3-1-2-1-3', '3-3-1-3', '4-5-1',
)

# Native lineup slots, viewed from our goal (bottom) towards the opponent.
SLOT_POSITIONS = {
    0: (.5, .91), 1: (.12, .74), 2: (.88, .74),
    3: (.34, .78), 4: (.5, .78), 5: (.66, .78),
    6: (.1, .62), 7: (.9, .62), 8: (.5, .63),
    9: (.35, .63), 10: (.65, .63), 11: (.5, .49),
    12: (.34, .49), 13: (.66, .49), 14: (.35, .34), 15: (.65, .34),
    16: (.88, .46), 17: (.12, .46), 18: (.5, .34),
    19: (.5, .12), 20: (.12, .22), 21: (.88, .22),
    22: (.5, .25), 23: (.34, .12), 24: (.66, .12),
}


def formation_name(code):
    return FORMATION_NAMES[code] if 0 <= code < len(FORMATION_NAMES) else f'Mã {code} (không được hỗ trợ)'


def lineup_positions(team):
    players=team['players'][:11]
    if not 0 <= team['formation'] < len(FORMATION_NAMES) or len(players)!=11 or any(p['slot'] not in SLOT_POSITIONS for p in players):
        return {p['pid']:SLOT_POSITIONS[p['slot']] for p in players if p['slot'] in SLOT_POSITIONS}
    rows=[1,*map(int,FORMATION_NAMES[team['formation']].split('-'))]
    ordered=sorted(players,key=lambda p:-(.1 if p['slot']==19 else SLOT_POSITIONS[p['slot']][1]))
    result={};cursor=0
    for row,count in enumerate(rows):
        line=sorted(ordered[cursor:cursor+count],key=lambda p:SLOT_POSITIONS[p['slot']][0])
        for i,player in enumerate(line):
            result[player['pid']]=(.5 if count==1 else .12+.76*i/(count-1),.9-.8*row/(len(rows)-1))
        cursor+=count
    return result


def formation_patterns(teams):
    patterns = {}
    for team in teams.values():
        if len(team['players']) >= 11:
            patterns.setdefault(team['formation'], set()).add(tuple(p['slot'] for p in team['players'][:11]))
    return {code: next(iter(slots)) for code, slots in patterns.items()
            if 0 <= code < len(FORMATION_NAMES) and len(slots) == 1 and len(set(next(iter(slots)))) == 11}


def read_tables(teams_blob, links_blob):
    teams, links = zlib.decompress(teams_blob), zlib.decompress(links_blob)
    if len(teams) < 12 or len(links) < 12:
        raise ValueError('Dữ liệu đội bóng bị thiếu.')
    version, kind, count = struct.unpack_from('<III', teams)
    if (version, kind) != (134300, 4) or len(teams) != 12 + count * 456:
        raise ValueError('Định dạng teams.dat không được hỗ trợ.')
    if struct.unpack_from('<III', links) != (version, 2, count) or len(links) != 12 + count * 520:
        raise ValueError('Định dạng teamplayerlinks.dat không được hỗ trợ.')
    result = {}
    for i in range(count):
        team_offset, link_offset = 12 + i * 456, 12 + i * 520
        tid = struct.unpack_from('<I', teams, team_offset)[0]
        link_id, size = struct.unpack_from('<II', links, link_offset)
        if tid != link_id or tid in result or size > 64:
            raise ValueError('Dữ liệu liên kết đội không hợp lệ.')
        players = []
        for j in range(size):
            shirt, slot, flags, pid = struct.unpack_from('<BBHI', links, link_offset + 8 + j * 8)
            players.append({'pid': pid, 'shirt': shirt, 'slot': slot, 'flags': flags})
        if len({p['pid'] for p in players}) != len(players):
            raise ValueError('ID cầu thủ bị trùng trong đội.')
        result[tid] = {'formation': teams[team_offset + 15], 'players': players}
    return result


def swap_lineup(teams_blob, links_blob, tid, first_pid, second_pid):
    teams = read_tables(teams_blob, links_blob)
    if tid not in teams or first_pid == second_pid:
        raise ValueError('Đội hoặc cầu thủ đã chọn không hợp lệ.')
    players = teams[tid]['players']
    indices = {entry['pid']: i for i, entry in enumerate(players)}
    if first_pid not in indices or second_pid not in indices:
        raise ValueError('Cầu thủ không còn trong đội.')
    i, j = indices[first_pid], indices[second_pid]
    if (i < 11) == (j < 11):
        raise ValueError('Hãy chọn một cầu thủ đá chính và một cầu thủ dự bị.')
    a, b = players[i], players[j]
    if a['flags'] != int(i < 11) or b['flags'] != int(j < 11):
        raise ValueError('Cầu thủ có vai trò đặc biệt; chưa thể đổi an toàn.')
    raw = bytearray(zlib.decompress(links_blob))
    count = struct.unpack_from('<I', raw, 8)[0]
    for index in range(count):
        off = 12 + index * 520
        if struct.unpack_from('<I', raw, off)[0] == tid:
            left, right = off + 8 + i * 8, off + 8 + j * 8
            first, second = bytearray(raw[left:left + 8]), bytearray(raw[right:right + 8])
            struct.pack_into('<H', first, 2, int(j < 11))
            struct.pack_into('<H', second, 2, int(i < 11))
            first[1], second[1] = b['slot'], a['slot']
            raw[left:left + 8], raw[right:right + 8] = second, first
            return zlib.compress(raw, 9)
    raise ValueError('Không tìm thấy đội trong dữ liệu.')


def change_formation(teams_blob, links_blob, tid, formation):
    teams = read_tables(teams_blob, links_blob)
    if tid not in teams or type(formation) is not int or not 0 <= formation <= 27:
        raise ValueError('Đội hoặc sơ đồ chưa được hỗ trợ.')
    patterns = formation_patterns(teams)
    if formation not in patterns or len(teams[tid]['players']) < 11:
        raise ValueError('Không xác định được mẫu vị trí sơ đồ duy nhất.')
    slots = patterns[formation]
    if len(set(slots)) != 11:
        raise ValueError('Mẫu vị trí sơ đồ không hợp lệ.')
    raw_teams = bytearray(zlib.decompress(teams_blob))
    raw_links = bytearray(zlib.decompress(links_blob))
    for index in range(struct.unpack_from('<I', raw_teams, 8)[0]):
        team_offset, link_offset = 12 + 456 * index, 12 + 520 * index
        if struct.unpack_from('<I', raw_teams, team_offset)[0] == tid:
            raw_teams[team_offset + 15] = formation
            for i, slot in enumerate(slots):
                raw_links[link_offset + 9 + 8 * i] = slot
            return zlib.compress(raw_teams, 9), zlib.compress(raw_links, 9)
    raise ValueError('Không tìm thấy đội trong dữ liệu.')


# ── transfers ───────────────────────────────────────────────────────────────

MY_TEAM = -1
FREE_AGENT = -2  # đích 'cầu thủ tự do': rút khỏi mọi CLB/đội của tôi, không vào đội nào
ROLE_BITS = (2, 16, 32, 4, 8)


def club_ids(team_catalog, teams_blob):
    raw=zlib.decompress(teams_blob)
    kinds={struct.unpack_from('<I',raw,12+456*i)[0]:struct.unpack_from('<I',raw,16+456*i)[0]
           for i in range(struct.unpack_from('<I',raw,8)[0])}
    known=set(team_catalog.get('club_ids',[]))
    national=set(team_catalog.get('national_ids',[]))
    club_kinds={kinds[tid] for tid in known if tid in kinds}
    national_kinds={kinds[tid] for tid in national if tid in kinds}
    # Unnamed teams can share a known league; ambiguous/special groups stay untouched.
    certain=club_kinds-national_kinds-set(range(9,14))-{17,0xffffffff}
    return (known | {tid for tid,kind in kinds.items() if kind in certain})-national


def squad_capacity(profile, config):
    try:
        level = profile['Prf']['Sta']['Fac'][2]
        capacity = config['Common']['Stadium']['AccomodationBoosts']['MaxSquadSize'][level]
    except (KeyError, IndexError, TypeError):
        raise ValueError('Không đọc được sức chứa đội của bạn. Hãy kết nối lại.') from None
    if type(level) is not int or level < 0 or type(capacity) is not int or not 16 <= capacity <= 64:
        raise ValueError('Sức chứa đội không hợp lệ.')
    return capacity


def replacement(players, outgoing, group, selected=None):
    candidates = [p for p in players[11:] if p['pid'] != outgoing and p['flags'] == 0
                  and (group(p['pid']) == 0) == (group(outgoing) == 0)]
    if selected is not None:
        candidates = [p for p in candidates if p['pid'] == selected]
    else:
        candidates.sort(key=lambda p: group(p['pid']) != group(outgoing))
    if not candidates:
        raise ValueError('Đội nguồn không còn dự bị phù hợp để thay người đá chính. Chọn người khác hoặc bổ sung cầu thủ trước.')
    return candidates[0]


def validate(profile, catalog, teams_blob, links_blob, capacity, affected):
    lineup=profile['Prf']['DrT']['Man']['LU']
    cards={c['PID']:c for c in profile['Prf']['PrPs']['PrPl'] if 1 in c.get('PPt',[])}
    if not 16 <= len(lineup) <= capacity or not lineup or cards[lineup[0]]['PGP']!=0:
        raise ValueError('Đội của tôi phải đủ 16 người, không vượt sức chứa và có thủ môn đá chính. Kiểm tra cả các nháp sửa vị trí.')
    tables=read_tables(teams_blob,links_blob)
    for tid in affected:
        rows=tables[tid]['players']
        keepers=[row for row in rows[:11] if row['slot']==0]
        if len(rows)<11 or len(keepers)!=1 or catalog['players'][str(keepers[0]['pid'])]['position_group']!=0:
            raise ValueError(f'CLB {tid} thiếu đội hình hoặc thủ môn hợp lệ. Kiểm tra các nháp sửa vị trí trước khi áp dụng.')


def move(profile, catalog, teams_blob, links_blob, team_catalog, capacity, *,
         pid, source, destination, source_replacement=None, target_starter=None):
    if type(pid) is not int or str(pid) not in catalog['players']:
        raise ValueError('Cầu thủ không tồn tại trong danh mục.')
    tables = read_tables(teams_blob, links_blob)
    clubs = club_ids(team_catalog,teams_blob)
    if destination not in clubs | {MY_TEAM, FREE_AGENT} or destination not in (MY_TEAM, FREE_AGENT) and destination not in tables:
        raise ValueError('Hãy chọn một CLB có dữ liệu hoặc Đội của tôi làm đích.')
    if destination == FREE_AGENT and source is None:
        raise ValueError('Cầu thủ này đã là cầu thủ tự do.')
    if source == destination or source is not None and source not in clubs | {MY_TEAM}:
        raise ValueError('Đội nguồn và đội đích phải khác nhau và là đội được hỗ trợ.')
    owned = profile['Prf']['DrT']['Man']['LU']
    if (pid in owned) != (source == MY_TEAM):
        raise ValueError('Trạng thái sở hữu đã thay đổi. Cầu thủ sở hữu phải chuyển từ Đội của tôi.')
    if source not in (None, MY_TEAM) and (source not in tables or pid not in [p['pid'] for p in tables[source]['players']]):
        raise ValueError('Cầu thủ không còn trong CLB nguồn.')
    if destination not in (MY_TEAM, FREE_AGENT) and any(p['pid'] == pid for p in tables[destination]['players']) and source != MY_TEAM:
        raise ValueError('Cầu thủ đã có trong CLB đích.')
    result, cat = copy.deepcopy(profile), copy.deepcopy(catalog)
    data, item = result['Prf'], cat['players'][str(pid)]
    manager = data['DrT']['Man']
    previous_manager = copy.deepcopy(manager)
    cards = data['PrPs']['PrPl']
    def group(player_id):
        card = next((c for c in cards if c['PID'] == player_id and 1 in c.get('PPt', [])), None)
        return card['PGP'] if card else cat['players'][str(player_id)]['position_group']
    raw_teams, raw_links = bytearray(zlib.decompress(teams_blob)), bytearray(zlib.decompress(links_blob))
    offsets = {struct.unpack_from('<I', raw_teams, 12 + 456*i)[0]: i for i in range(len(tables))}
    changed = set()

    def update_roles(tid, outgoing, incoming, flags):
        rows = tables[tid]['players']
        off = 12 + 456 * offsets[tid]
        for j, bit in enumerate(ROLE_BITS):
            role = struct.unpack_from('<I', raw_teams, off + 324 + j*4)[0]
            if role == outgoing or flags & bit:
                struct.pack_into('<I', raw_teams, off + 324 + j*4, incoming)
                for row in rows:
                    row['flags'] &= ~bit
                    if row['pid'] == incoming:
                        row['flags'] |= bit

    def remove_native(tid, selected=None):
        rows = tables[tid]['players']
        index = next(i for i, row in enumerate(rows) if row['pid'] == pid)
        outgoing = rows[index]
        if len(rows) <= 11:
            raise ValueError(f'CLB {tid} cần giữ ít nhất 11 cầu thủ.')
        if index < 11:
            promoted = replacement(rows, pid, group, selected)
            rows.remove(promoted)
            rows[index] = dict(promoted, slot=outgoing['slot'], flags=outgoing['flags'])
            successor = promoted['pid']
        else:
            rows.pop(index)
            successor = next((r['pid'] for r in rows[:11] if group(r['pid']) == group(pid)), rows[1]['pid'])
        update_roles(tid, pid, successor, outgoing['flags'] & ~1)
        changed.add(tid)

    if source == MY_TEAM:
        lineup = manager['LU']
        if len(lineup) <= 16:
            raise ValueError('Đội của tôi phải giữ ít nhất 16 cầu thủ.')
        if group(pid) == 0 and sum(group(p) == 0 for p in lineup) <= 1:
            raise ValueError('Không thể chuyển thủ môn cuối cùng ra khỏi đội.')
        index = lineup.index(pid)
        if index < 11:
            rows = [{'pid': p, 'flags': int(i < 11)} for i, p in enumerate(lineup)]
            promoted = replacement(rows, pid, group, source_replacement)['pid']
            j = lineup.index(promoted)
            lineup[index], lineup[j] = lineup[j], lineup[index]
        lineup.remove(pid)
        for card in cards:
            if card['PID'] == pid:
                card['PPt'] = [pool for pool in card.get('PPt', []) if pool != 1]
        cards[:] = [card for card in cards if card.get('PPt')]

    # Native registrations remember the former club while the owned-player filter hides its card.
    for tid in sorted(clubs & set(tables)):
        if tid != destination and any(row['pid'] == pid for row in tables[tid]['players']):
            if destination == MY_TEAM:
                rows = tables[tid]['players']
                if pid in [row['pid'] for row in rows[:11]]:
                    replacement(rows, pid, group)
            else:
                remove_native(tid, source_replacement if tid == source else None)

    if destination == MY_TEAM:
        if type(capacity) is not int or not 16 <= capacity <= 64 or len(manager['LU']) >= capacity:
            raise ValueError('Đội của tôi đã đầy theo sức chứa hiện tại.')
        if not item.get('available') or item.get('hidden') or item.get('retired'):
            raise ValueError('Cầu thủ này chưa được bản game hỗ trợ nhận vào đội.')
        existing = [c for c in cards if c['PID'] == pid]
        for pool in (0, 4):
            if sum(pool in c.get('PPt', []) for c in existing) > 1:
                raise ValueError('Có nhiều thẻ thị trường/mua lại trùng nhau; chưa thể chuyển an toàn.')
        card = copy.deepcopy(next((c for pool in (0, 4) for c in existing if pool in c.get('PPt', [])), item['profile']))
        for entry in existing:
            entry['PPt'] = [pool for pool in entry.get('PPt', []) if pool not in (0, 4)]
        cards[:] = [entry for entry in cards if entry.get('PPt')]
        shirts = {c.get('ShN') for c in cards if 1 in c.get('PPt', [])}
        card.update(PPt=[1], Sig=True, En=37500, ShN=next(n for n in range(1, 100) if n not in shirts))
        cards.append(card)
        lineup = manager['LU']
        lineup.append(pid)
        if target_starter is not None:
            if target_starter not in lineup[:11] or (group(target_starter) == 0) != (group(pid) == 0):
                raise ValueError('Vị trí đá chính không phù hợp; thủ môn phải thay thủ môn.')
            index = lineup.index(target_starter)
            lineup[index], lineup[-1] = lineup[-1], lineup[index]
        elif len(lineup) > 19:
            lineup[18], lineup[-1] = lineup[-1], lineup[18]
    elif destination != FREE_AGENT:
        rows = tables[destination]['players']
        if any(row['pid'] == pid for row in rows):
            if target_starter is not None:
                raise ValueError('Cầu thủ trở về CLB gốc sẽ giữ vị trí hiện có. Có thể đổi đội hình sau khi chuyển.')
        else:
            if len(rows) >= 64:
                raise ValueError('CLB đích đã đủ 64 cầu thủ.')
            shirts = {row['shirt'] for row in rows}
            incoming = {'pid': pid, 'shirt': next(n for n in range(1, 100) if n not in shirts),
                        'slot': item['position'], 'flags': 0}
            if not 0 <= incoming['slot'] <= 24:
                raise ValueError('Vị trí cầu thủ chưa được hỗ trợ.')
            if target_starter is not None:
                if target_starter not in [row['pid'] for row in rows[:11]] or (group(target_starter) == 0) != (group(pid) == 0):
                    raise ValueError('Vị trí đá chính không phù hợp; thủ môn phải thay thủ môn.')
                index = next(i for i, row in enumerate(rows) if row['pid'] == target_starter)
                displaced = rows[index]
                incoming.update(slot=displaced['slot'], flags=displaced['flags'])
                rows[index] = incoming
                rows.append(dict(displaced, flags=0))
                update_roles(destination, target_starter, pid, displaced['flags'] & ~1)
            else:
                rows.append(incoming)
            changed.add(destination)

    if destination == FREE_AGENT:
        item['native_teams'] = [tid for tid in item.get('native_teams', []) if tid not in clubs]
    elif destination != MY_TEAM:
        item['native_teams'] = [tid for tid in item.get('native_teams', []) if tid not in clubs]
        item['native_teams'].insert(0, destination)
    for section, field in (('TrMP', 'TrMPI'), ('PrEM', 'ScPl'), ('RcPls', 'RcPl')):
        if field in data.get(section, {}):
            data[section][field] = [offer for offer in data[section][field] if offer['PID'] != pid]
    if not data.get('PrEM', {}).get('ScPl') and 'PrEM' in data:
        data['PrEM']['SRT'] = 0
    if source == MY_TEAM or destination == MY_TEAM:
        result.pop('matchday_pending_signing', None)
        result.pop('matchday_repair_pending', None)
    synchronize(result, previous_manager)
    for tid in changed:
        rows = tables[tid]['players']
        off = 12 + 520 * offsets[tid]
        struct.pack_into('<I', raw_links, off + 4, len(rows))
        raw_links[off + 8:off + 520] = bytes(512)
        for i, row in enumerate(rows):
            struct.pack_into('<BBHI', raw_links, off + 8 + 8*i, row['shirt'], row['slot'], row['flags'], row['pid'])
    new_teams, new_links = zlib.compress(raw_teams, 9), zlib.compress(raw_links, 9)
    validate(result,cat,new_teams,new_links,capacity,changed)
    return result, cat, new_teams, new_links, sorted(changed)
