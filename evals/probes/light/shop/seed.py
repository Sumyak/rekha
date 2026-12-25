import random
from datetime import timedelta
from decimal import Decimal
from django.utils.timezone import now
from django_scopes import scopes_disabled
from pretix.base.models import *
random.seed(4)
F="Mira Jonas Lena Tomas Ida Paul Nora Emil Clara Felix Hanna Oskar Greta Leo Maya Anton Selma Karl Edda Bruno".split()
L="Weber Lindt Brandt Ott Kern Vogel Haas Busch Roth Seidel Marx Pohl Engel Thoma Lang Wirth".split()
NOTE=["Wheelchair seat, call before she arrives","Prefers the balcony, promised row 2","Paid cash at the counter in October","Old member, waive the fee","Allergic to nuts, told the kitchen","Speaks only Polish, ask Ania"]
with scopes_disabled():
    o=Organizer.objects.create(name="Kleines Theater",slug="kleines")
    u=User.objects.create_superuser("owner@shop.example","owner")
    t=Team.objects.create(organizer=o,name="Admin",all_events=True,all_event_permissions=True,all_organizer_permissions=True) if hasattr(Team,'all_event_permissions') else Team.objects.create(organizer=o,name="Admin",all_events=True)
    t.members.add(u)
    cs=[]
    for i in range(48):
        f,l=random.choice(F),random.choice(L)
        cs.append(Customer.objects.create(organizer=o,identifier=f"C{i:05d}",email=f"{f}.{l}{i}@mail.example".lower(),name_parts={"_scheme":"given_family","given_name":f,"family_name":l},notes=random.choice(NOTE) if i%3==0 else None))
    for n,(name,slug) in enumerate([("Spring programme: Chamber night","chamber"),("Spring programme: Puppet week","puppets"),("Spring programme: Jazz cellar","jazz")]):
        e=Event.objects.create(organizer=o,name=name,slug=slug,date_from=now()+timedelta(days=90+n*7),plugins="pretix.plugins.banktransfer",currency="EUR",live=True,comment="Typed in by hand from the paper calendar")
        it=e.items.create(name="Seat",default_price=Decimal("18.00"),admission=True)
        q=e.quotas.create(name="All",size=80); q.items.add(it)
        for i in range(20):
            c=random.choice(cs); paid=random.random()<.7
            od=Order.objects.create(event=e,email=c.email,customer=c,status="p" if paid else "n",datetime=now(),expires=now()+timedelta(days=14),total=Decimal("18.00"),locale="en",sales_channel=o.sales_channels.get(identifier="web"),comment=random.choice(NOTE) if i%4==0 else "")
            od.positions.create(item=it,price=Decimal("18.00"),attendee_name_parts=c.name_parts)
    print(Order.objects.count(),Customer.objects.exclude(notes=None).count())
