(define (problem ensure_comfortable_seating)
  (:domain robot2)
  (:objects
    robot2 - robot
    sofa - object
    chair1 - object
    chair2 - object
    livingRoom - object
  )
  (:init
    (at robot2 livingRoom)
    (at-location sofa livingRoom)
    (at-location chair1 livingRoom)
    (at-location chair2 livingRoom)
    (inaction robot2)
  )
  (:goal
    (and
      (furniture-arranged)
    )
  )
)