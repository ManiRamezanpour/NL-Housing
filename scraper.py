import os
import time
import json
import requests
from dotenv import load_dotenv
import discord
from discord import Webhook
import aiohttp
import asyncio
import re
import traceback
import urllib.parse
import html
from bs4 import BeautifulSoup
from curl_cffi.requests import AsyncSession

# Load environment variables
load_dotenv()

# Constants
CHECK_INTERVAL = 300  # 5 minutes

# Discord webhook URLs
PLAZA_WEBHOOK_URL = os.getenv('PLAZA_WEBHOOK_URL')
CODOMO_WEBHOOK_URL = os.getenv('CODOMO_WEBHOOK_URL')

# Telegram bot settings
TELEGRAM_BOT_TOKEN = os.getenv('TELEGRAM_BOT_TOKEN')
TELEGRAM_CHAT_ID = os.getenv('TELEGRAM_CHAT_ID')
TELEGRAM_ENABLED = bool(TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID)

# Scraper configurations
SCRAPERS = {
    'plaza': {
        'name': 'Plaza',
        'api_url': "https://mosaic-plaza-aanbodapi.zig365.nl/api/v1/actueel-aanbod?limit=60&locale=en_GB&page=0&sort=%2BreactionData.aangepasteTotaleHuurprijs",
        'webhook_url': PLAZA_WEBHOOK_URL,
        'base_url': 'https://plaza.newnewnew.space',
        'color': discord.Color.blue(),
        'emoji': '🏢',
        'seen_file': 'seen_listings_plaza.json'
    },
    'codomo': {
        'name': 'Codomo',
        'list_url': 'https://codomo.eu/homes/nl/en?city=eindhoven',
        'webhook_url': CODOMO_WEBHOOK_URL,
        'base_url': 'https://codomo.eu',
        'color': discord.Color.green(),
        'emoji': '🏡',
        'seen_file': 'seen_listings_codomo.json'
    }
}

# Codomo shows 25 homes per page; stop after this many pages as a safety net
CODOMO_MAX_PAGES = 10

# API payload for Plaza
PLAZA_PAYLOAD = {
    "filters": {
        "$and": [
            {
                "$and": [
                    {"municipality.id": {"$eq": "15867"}},  # Eindhoven municipality ID
                    {"regio.id": {"$eq": "7"}},            # Noord-Brabant region ID
                    {"land.id": {"$eq": "524"}}            # Netherlands country ID
                ]
            }
        ]
    },
    "hidden-filters": {
        "$and": [
            {"dwellingType.categorie": {"$eq": "woning"}},
            {"rentBuy": {"$eq": "Huur"}},
            {"isExtraAanbod": {"$eq": ""}},
            {"isWoningruil": {"$eq": ""}},
            {
                "$and": [
                    {
                        "$or": [
                            {"street": {"$like": ""}},
                            {"houseNumber": {"$like": ""}},
                            {"houseNumberAddition": {"$like": ""}}
                        ]
                    },
                    {
                        "$or": [
                            {"street": {"$like": ""}},
                            {"houseNumber": {"$like": ""}},
                            {"houseNumberAddition": {"$like": ""}}
                        ]
                    }
                ]
            }
        ]
    }
}

# Headers to mimic a browser request
HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/114.0.0.0 Safari/537.36',
    'Accept': 'application/json',
    'Accept-Language': 'en-US,en;q=0.9',
    'Content-Type': 'application/json'
}

async def get_plaza_listings():
    """Fetch listings from the Plaza API."""
    listings = []
    
    try:
        print("🏢 Fetching Plaza listings...")
        async with aiohttp.ClientSession() as session:
            headers = HEADERS.copy()
            headers.update({
                'Referer': 'https://plaza.newnewnew.space/en/availables-places/living-place',
                'Origin': 'https://plaza.newnewnew.space'
            })
            
            async with session.post(
                SCRAPERS['plaza']['api_url'], 
                headers=headers,
                json=PLAZA_PAYLOAD
            ) as response:
                if response.status != 200:
                    print(f"Error: Plaza API returned status code {response.status}")
                    return listings
                
                data = await response.json()
                
                if data and 'data' in data:
                    items = data['data']
                    print(f"Plaza API returned {len(items)} items")
                    
                    for item in items:
                        try:
                            listing_id = str(item.get('id', ''))
                            
                            # Extract address components
                            street = item.get('street', '')
                            house_number = item.get('houseNumber', '')
                            house_number_addition = item.get('houseNumberAddition', '')
                            
                            # Get city info
                            city_name = ''
                            if isinstance(item.get('city'), dict):
                                city_name = item['city'].get('name', '')
                            else:
                                city_name = item.get('city', '')
                            
                            postal_code = item.get('postalcode', '')
                            
                            # Format the title
                            title_parts = [p for p in [street, house_number, house_number_addition] if p]
                            title = f"{' '.join(title_parts)}"
                            if postal_code or city_name:
                                title += f", {postal_code} {city_name}".strip()
                            
                            # Extract other details
                            price = ''
                            if item.get('totalRent'):
                                price = f"€{float(item['totalRent']):.2f}"
                            elif item.get('netRent'):
                                price = f"€{float(item['netRent']):.2f}"
                            else:
                                price = 'No price info'
                            
                            area = ''
                            if item.get('areaDwelling'):
                                area = f"{item['areaDwelling']} m²"
                            else:
                                area = 'No area info'
                            
                            property_type = ''
                            if isinstance(item.get('dwellingType'), dict):
                                property_type = item['dwellingType'].get('name', '')
                            else:
                                property_type = item.get('objectType', '')
                            
                            floor = ''
                            if isinstance(item.get('floor'), dict):
                                floor = item['floor'].get('name', '')
                            
                            # Extract image URL
                            img_url = ''
                            if item.get('pictures') and len(item['pictures']) > 0:
                                if isinstance(item['pictures'][0], dict) and 'url' in item['pictures'][0]:
                                    img_url = item['pictures'][0]['url']
                                elif isinstance(item['pictures'][0], dict) and 'uri' in item['pictures'][0]:
                                    img_url = item['pictures'][0]['uri']
                            
                            if img_url and not img_url.startswith(('http://', 'https://')):
                                img_url = f"https://plaza.newnewnew.space{img_url}"
                            
                            # Create link
                            cleaned_title = re.sub(r'[^a-z0-9]', '-', title.lower())
                            cleaned_title = re.sub(r'-+', '-', cleaned_title).strip('-')
                            
                            link = f"https://plaza.newnewnew.space/en/availables-places/living-place/details/{listing_id}"
                            if cleaned_title:
                                link += f"-{cleaned_title}"
                            
                            if not title or title.isspace():
                                continue
                            
                            listing = {
                                'id': listing_id,
                                'title': title,
                                'price': price,
                                'area': area,
                                'property_type': property_type,
                                'floor': floor,
                                'link': link,
                                'img_url': img_url,
                                'publication_date': item.get('publicationDate', ''),
                                'timestamp': time.time(),
                                'source': 'plaza'
                            }
                            
                            listings.append(listing)
                            
                        except Exception as e:
                            print(f"Error processing Plaza listing: {e}")
                            continue
                    
                    print(f"Found {len(listings)} Plaza listings")
        
    except Exception as e:
        print(f"Error fetching Plaza listings: {e}")
    
    return listings

def parse_codomo_page(page_html):
    """Parse the listing cards from one Codomo search results page."""
    soup = BeautifulSoup(page_html, 'html.parser')
    listings = []

    for article in soup.find_all('article'):
        try:
            link_el = article.select_one('h3 a[href]')
            if not link_el:
                continue

            href = link_el['href']
            title = link_el.get_text(strip=True)

            # Details are rendered twice (mobile + desktop), so dedupe while keeping order
            details = list(dict.fromkeys(li.get_text(' ', strip=True) for li in article.find_all('li')))

            area = next((d.replace('m 2', 'm²') for d in details if re.search(r'\bm 2$', d)), 'No area info')
            floor = next((d for d in details if d.endswith('floor')), '')
            property_type = next(
                (d for d in details if d == 'Studio' or 'bedroom' in d or 'room' in d.lower()), ''
            )
            furnishing = next((d for d in details if 'furnished' in d.lower()), '')
            student_only = 'Student only' in details
            # The complex name is the last detail item (e.g. "Philips Bedrijfsschool")
            complex_name = details[-1] if details else ''

            texts = [el.get_text(' ', strip=True) for el in article.find_all(['span', 'p'])]
            price = next((t for t in texts if re.fullmatch(r'€[\d,.]+', t)), 'No price info')
            if price != 'No price info':
                price += '/month'
            service_costs = next((t for t in texts if t.startswith('*Excl.')), '')
            m = re.search(r'€[\d,.]+', service_costs)
            if m and price != 'No price info':
                price += f" (+{m.group(0)} service costs)"
            available = next((t for t in texts if re.fullmatch(r'[A-Z][a-z]{2} \d{1,2}, \d{4}', t)), '')

            img = article.find('img')
            img_url = img.get('src', '') if img else ''

            type_parts = [p for p in [property_type, furnishing, 'Student only' if student_only else ''] if p]

            listings.append({
                'id': href,
                'title': title,
                'price': price,
                'area': area,
                'property_type': ', '.join(type_parts) or 'Unknown',
                'floor': floor,
                'house_type': complex_name,
                'available': available,
                'link': f"https://codomo.eu{href}",
                'img_url': img_url,
                'timestamp': time.time(),
                'source': 'codomo'
            })
        except Exception as e:
            print(f"Error processing Codomo listing: {e}")
            continue

    return listings

async def get_codomo_listings():
    """Fetch Eindhoven listings from Codomo (all result pages).

    Codomo sits behind Cloudflare bot protection, which rejects aiohttp/requests,
    so this uses curl_cffi to send the request with a Chrome browser fingerprint.
    """
    listings = []
    seen_ids = set()

    try:
        print("🏡 Fetching Codomo listings...")
        async with AsyncSession(impersonate='chrome') as session:
            for page in range(1, CODOMO_MAX_PAGES + 1):
                url = SCRAPERS['codomo']['list_url']
                if page > 1:
                    url += f"&page={page}"

                response = await session.get(url, timeout=30)
                if response.status_code != 200:
                    print(f"Error: Codomo returned status code {response.status_code} for page {page}")
                    break

                page_listings = [l for l in parse_codomo_page(response.text) if l['id'] not in seen_ids]
                if not page_listings:
                    break

                for listing in page_listings:
                    seen_ids.add(listing['id'])
                listings.extend(page_listings)

                if f"page={page + 1}" not in response.text:
                    break

        print(f"Found {len(listings)} Codomo listings")
    except Exception as e:
        print(f"Error fetching Codomo listings: {e}")

    return listings

async def send_discord_notification(listing, webhook_url, source_config):
    """Send a notification to Discord about a new listing."""
    if not webhook_url:
        print(f"No webhook URL configured for {source_config['name']}")
        return
        
    try:
        async with aiohttp.ClientSession() as session:
            webhook = Webhook.from_url(webhook_url, session=session)
            
            embed = discord.Embed(
                title=f"{source_config['emoji']} New {source_config['name']} Listing!",
                description=f"**{listing['title']}**",
                color=source_config['color'],
                url=listing['link']
            )
            
            # Add fields with details
            embed.add_field(name="Price", value=listing['price'], inline=True)
            embed.add_field(name="Area", value=listing['area'], inline=True)
            embed.add_field(name="Property Type", value=listing['property_type'], inline=True)
            
            if listing.get('floor'):
                embed.add_field(name="Floor", value=listing['floor'], inline=True)
            
            if listing.get('house_type'):
                embed.add_field(name="House Type", value=listing['house_type'], inline=True)

            if listing.get('available'):
                embed.add_field(name="Available", value=listing['available'], inline=True)
            
            # Add image if available
            if listing['img_url']:
                embed.set_image(url=listing['img_url'])
            
            # Add footer with timestamp and source
            embed.set_footer(
                text=f"{source_config['name']} • {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(listing['timestamp']))}"
            )
            
            await webhook.send(embed=embed)
            print(f"✅ Sent {source_config['name']} notification for: {listing['title']}")
    except Exception as e:
        print(f"❌ Error sending {source_config['name']} notification: {e}")

async def send_telegram_notification(listing, source_config):
    """Send a notification to Telegram about a new listing."""
    if not TELEGRAM_ENABLED:
        return

    lines = [
        f"{source_config['emoji']} <b>New {html.escape(source_config['name'])} Listing!</b>",
        "",
        f"<b>{html.escape(listing['title'])}</b>",
        f"💶 Price: {html.escape(listing['price'])}",
        f"📐 Area: {html.escape(listing['area'])}",
        f"🏷 Property Type: {html.escape(listing['property_type'])}",
    ]
    if listing.get('floor'):
        lines.append(f"🪜 Floor: {html.escape(listing['floor'])}")
    if listing.get('house_type'):
        lines.append(f"🏘 House Type: {html.escape(listing['house_type'])}")
    if listing.get('available'):
        lines.append(f"📅 Available: {html.escape(listing['available'])}")
    lines.append("")
    lines.append(f'<a href="{html.escape(listing["link"])}">View listing</a>')
    text = "\n".join(lines)

    api_base = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}"

    try:
        async with aiohttp.ClientSession() as session:
            # Try sending with the photo first; fall back to a text message if that fails
            if listing['img_url']:
                async with session.post(f"{api_base}/sendPhoto", json={
                    'chat_id': TELEGRAM_CHAT_ID,
                    'photo': listing['img_url'],
                    'caption': text,
                    'parse_mode': 'HTML'
                }) as response:
                    if response.status == 200:
                        print(f"✅ Sent {source_config['name']} Telegram notification for: {listing['title']}")
                        return
                    print(f"⚠️  Telegram sendPhoto failed ({response.status}): {await response.text()}")

            async with session.post(f"{api_base}/sendMessage", json={
                'chat_id': TELEGRAM_CHAT_ID,
                'text': text,
                'parse_mode': 'HTML'
            }) as response:
                if response.status == 200:
                    print(f"✅ Sent {source_config['name']} Telegram notification for: {listing['title']}")
                else:
                    print(f"❌ Telegram sendMessage failed ({response.status}): {await response.text()}")
    except Exception as e:
        print(f"❌ Error sending {source_config['name']} Telegram notification: {e}")

async def send_telegram_status(text):
    """Send a plain status message to Telegram (e.g. when a check finds nothing new)."""
    if not TELEGRAM_ENABLED:
        return

    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage", json={
                'chat_id': TELEGRAM_CHAT_ID,
                'text': text
            }) as response:
                if response.status != 200:
                    print(f"❌ Telegram status message failed ({response.status}): {await response.text()}")
    except Exception as e:
        print(f"❌ Error sending Telegram status message: {e}")

def load_seen_listings(filename):
    """Load previously seen listings from a JSON file."""
    try:
        with open(filename, 'r') as f:
            return json.load(f)
    except FileNotFoundError:
        return []

def save_seen_listings(listings, filename):
    """Save seen listings to a JSON file."""
    with open(filename, 'w') as f:
        json.dump(listings, f)

async def process_scraper(scraper_name, scraper_config):
    """Process a single scraper."""
    if not scraper_config['webhook_url'] and not TELEGRAM_ENABLED:
        print(f"⚠️  Skipping {scraper_name} - no notification channel configured")
        return
    
    print(f"\n🔍 Processing {scraper_config['name']} scraper...")
    
    # Load seen listings for this scraper
    seen_listings = load_seen_listings(scraper_config['seen_file'])
    
    # Get listings based on scraper type
    if scraper_name == 'plaza':
        current_listings = await get_plaza_listings()
    elif scraper_name == 'codomo':
        current_listings = await get_codomo_listings()
    else:
        print(f"Unknown scraper: {scraper_name}")
        return
    
    if not current_listings:
        print(f"No {scraper_config['name']} listings found")
        await send_telegram_status(
            f"{scraper_config['emoji']} {scraper_config['name']}: no listings found "
            f"(checked at {time.strftime('%H:%M')})"
        )
        return
    
    # Check for new listings
    new_listings = []
    for listing in current_listings:
        if listing['id'] not in seen_listings:
            print(f"🆕 New {scraper_config['name']} listing: {listing['title']} (ID: {listing['id']})")
            new_listings.append(listing)
            seen_listings.append(listing['id'])
        else:
            print(f"👀 Known {scraper_config['name']} listing: {listing['title']}")
    
    print(f"📊 {scraper_config['name']}: {len(new_listings)} new listings out of {len(current_listings)} total")

    if not new_listings:
        await send_telegram_status(
            f"{scraper_config['emoji']} {scraper_config['name']}: nothing new "
            f"({len(current_listings)} listings, checked at {time.strftime('%H:%M')})"
        )

    # Send notifications for new listings
    for listing in new_listings:
        if scraper_config['webhook_url']:
            await send_discord_notification(listing, scraper_config['webhook_url'], scraper_config)
        await send_telegram_notification(listing, scraper_config)
    
    # Save updated seen listings
    save_seen_listings(seen_listings, scraper_config['seen_file'])

async def main():
    """Main function to run all scrapers."""
    print("🚀 Starting Combined Apartment Scraper...")
    print(f"📅 Check interval: {CHECK_INTERVAL} seconds")
    
    # Check which scrapers are enabled
    if TELEGRAM_ENABLED:
        print("✅ Telegram notifications enabled")
    else:
        print("⚠️  Telegram notifications disabled (set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID)")

    enabled_scrapers = []
    for name, config in SCRAPERS.items():
        if config['webhook_url'] or TELEGRAM_ENABLED:
            enabled_scrapers.append(name)
            channels = [c for c, on in (('Discord', config['webhook_url']), ('Telegram', TELEGRAM_ENABLED)) if on]
            print(f"✅ {config['name']} scraper enabled ({', '.join(channels)})")
        else:
            print(f"⚠️  {config['name']} scraper disabled (no Discord webhook or Telegram configured)")
    
    if not enabled_scrapers:
        print("❌ No scrapers enabled! Please configure Discord webhook URLs or Telegram settings in your .env file")
        return
    
    while True:
        try:
            print(f"\n{'='*50}")
            print(f"🔄 Starting scrape cycle at {time.strftime('%Y-%m-%d %H:%M:%S')}")
            print(f"{'='*50}")
            
            # Process all enabled scrapers
            tasks = []
            for scraper_name in enabled_scrapers:
                tasks.append(process_scraper(scraper_name, SCRAPERS[scraper_name]))
            
            # Run all scrapers concurrently
            await asyncio.gather(*tasks)
            
            print(f"\n✅ Scrape cycle completed. Next check in {CHECK_INTERVAL} seconds...")
            await asyncio.sleep(CHECK_INTERVAL)
            
        except Exception as e:
            print(f"❌ Error in main loop: {e}")
            print("Traceback:", traceback.format_exc())
            await asyncio.sleep(60)  # Wait a minute before retrying

if __name__ == "__main__":
    asyncio.run(main()) 
