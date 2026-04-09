with open("core/database.py", "r", encoding="utf-8") as f:
    content = f.read()

# Add imports
content = content.replace(
    "Boolean, Text, ForeignKey, Index, UniqueConstraint, event, text",
    "Boolean, Text, ForeignKey, Index, UniqueConstraint, event, text, select, and_"
)

if "List" not in content:
    content = content.replace("from typing import Optional, AsyncGenerator", "from typing import Optional, AsyncGenerator, List, Tuple")

new_funcs = """

async def list_active_routes() -> List[Route]:
    async with AsyncSessionLocal() as session:
        result = await session.execute(select(Route).where(Route.is_active == True))
        return list(result.scalars().all())

async def add_route(origin_code: str, origin_name: str, dest_code: str, dest_name: str) -> Tuple[str, Route]:
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            select(Route)
            .where(and_(
                Route.origin_code == origin_code.upper(),
                Route.dest_code == dest_code.upper(),
                Route.mode == 'flexible',
                Route.fixed_date.is_(None),
                Route.trip_type == 'oneway'
            ))
        )
        route = result.scalar_one_or_none()

        if route:
            if route.is_active:
                return ("already_active", route)
            else:
                route.is_active = True
                route.origin_name = origin_name
                route.dest_name = dest_name
                route.updated_at = datetime.now(timezone.utc)
                session.add(route)
                await session.commit()
                await session.refresh(route)
                return ("reactivated", route)
        else:
            new_route = Route(
                origin_code=origin_code.upper(),
                origin_name=origin_name,
                dest_code=dest_code.upper(),
                dest_name=dest_name,
                mode='flexible',
                trip_type='oneway',
                is_active=True
            )
            session.add(new_route)
            await session.commit()
            await session.refresh(new_route)
            return ("created", new_route)

async def deactivate_route(route_id: int) -> Optional[Route]:
    async with AsyncSessionLocal() as session:
        result = await session.execute(select(Route).where(Route.id == route_id))
        route = result.scalar_one_or_none()
        
        if not route or not route.is_active:
            return None
            
        route.is_active = False
        route.updated_at = datetime.now(timezone.utc)
        session.add(route)
        await session.commit()
        await session.refresh(route)
        return route
"""

# print output instead of writing it so I can show it to the user.
print(content + new_funcs)
