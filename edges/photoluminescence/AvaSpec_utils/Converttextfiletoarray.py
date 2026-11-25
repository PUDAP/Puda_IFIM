file = open('dog_breeds.txt')
with open('dog_breeds.txt', 'r') as reader:
     # Read & print the entire file
    print(reader.read())
def readFile(file):
        fileObj = open(file, "r") #opens the file in read mode
        words = fileObj.read().splitlines() #puts the file into an array
        fileObj.close()
        return words


