(define (problem preparesnacksanddrinks_robot1)
 (:domain robot1)
 (:objects
   robot1 - robot
   spatula kettle lettuce mug knife egg tomato dishSponge kitchen sinkBasin diningArea table plant couch tv chair shower sink bed desk livingRoom bathroom bedroom initiallocation storageArea counterTop diningTable fridge drawer cabinet shelvingUnit startinglocation cuttingBoard stoveBurner stoveKnob lightSwitch faucet coffeeMachine microwave toaster bread butterKnife spoon fork plate pan bowl cup pepperShaker saltShaker dishSponge soapBottle vase window fridge stool diningTable housePlant chair shelf statue kettle apple wineBottle garbageCan pot egg mug coffeeMachine faucet tomato spoon fork toaster book sinkBasin cabinet shelvingUnit 
 )
 (:init
   (at robot1 initiallocation)
   (at-location spatula kitchen)
   (at-location kettle kitchen)
   (at-location lettuce sinkBasin)
   (at-location mug sinkBasin)
   ; Ensure robot is not in action initially
   ; Remove or modify this line if needed: 
   ; (inaction robot1) 
 )
 (:goal
   (and 
     ; Define specific goals here, e.g.,
     ; (holding robot1 mug)
     ; (holding robot1 kettle)
     ; etc.
   )
 )
)